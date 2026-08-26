#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
hot_stocks.py — 热点股票关注表
在 aggregate（汇总表）的基础上筛选，只推送：
  - 提及次数 > 3
  - 动作为「买入」或「持仓」
推送频次：汇总表推送后 1 分钟推送。

用法：
    python hot_stocks.py          → 输出到 WeCom + pending
    python hot_stocks.py --dry    → 仅打印，不推送
"""

import json, os, sys, time
from datetime import datetime, timezone, timedelta
from collections import defaultdict

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(BASE, "monitor_state.json")
CONFIG_FILE = os.path.join(BASE, "config.json")
PENDING_DIR = os.path.join(BASE, "pending")
PENDING_FILE = os.path.join(PENDING_DIR, "pending_hot_stocks.txt")
LOG_DIR = os.path.join(BASE, "wecomlog")

CAT_PRIORITY = {"买入": 4, "卖出": 4, "空仓": 3, "持仓": 2, "关注": 1}
LABELS = {"买入": "📗买入", "卖出": "📕卖出", "持仓": "📘持仓", "空仓": "⚪空仓", "关注": "👀关注"}
HOT_ACTIONS = {"买入", "持仓", "卖出"}  # 买入/持仓/卖出均纳入热点
HOT_COUNT_MIN = 3  # 提及次数 >= 3


def load_config():
    if not os.path.exists(CONFIG_FILE):
        return {"wecom_webhooks": [], "push_enabled": False}
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        if "wecom_webhook" in cfg and "wecom_webhooks" not in cfg:
            cfg["wecom_webhooks"] = [cfg["wecom_webhook"]] if cfg.get("wecom_webhook") else []
        return cfg
    except Exception:
        return {"wecom_webhooks": [], "push_enabled": False}


def write_log(entry_type, status, summary):
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        now = datetime.now(timezone(timedelta(hours=8)))
        log_file = os.path.join(LOG_DIR, f"{now.strftime('%Y-%m-%d')}.log")
        ts = now.strftime("%H:%M:%S")
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] [{entry_type}] [{status}] {summary}\n")
    except Exception as e:
        print(f"[warn] write_log: {e}")


def save_pending(content):
    try:
        os.makedirs(PENDING_DIR, exist_ok=True)
        with open(PENDING_FILE, "w", encoding="utf-8") as f:
            f.write(content)
    except Exception as e:
        print(f"[warn] pending file: {e}")


def aggregate_today():
    """从 monitor_state.json 读取当日数据，聚合后返回所有股票行。"""
    if not os.path.exists(STATE_FILE):
        return []

    with open(STATE_FILE, "r", encoding="utf-8") as f:
        state = json.load(f)

    today = state.get("today", "")
    if today != datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d"):
        return []

    seen = state.get("seen", {})
    stock_data = defaultdict(lambda: {"actions": defaultdict(list), "users": set(), "count": 0})

    for key, entry in seen.items():
        if ":" not in key:
            continue
        user_name = key.split(":", 1)[0]
        stocks = entry.get("stocks", {})
        if not isinstance(stocks, dict):
            continue

        for cat, names in stocks.items():
            if not isinstance(names, list):
                continue
            for sname in names:
                sd = stock_data[sname]
                sd["actions"][cat].append(user_name)
                sd["users"].add(user_name)
                sd["count"] += 1

    if not stock_data:
        return []

    rows = []
    for sname, sd in stock_data.items():
        best_cat = max(sd["actions"].keys(), key=lambda c: CAT_PRIORITY.get(c, 0))
        rows.append({
            "stock": sname,
            "action": best_cat,
            "action_label": LABELS.get(best_cat, best_cat),
            "bloggers": sorted(sd["users"]),
            "blogger_str": "、".join(sorted(sd["users"])),
            "count": sd["count"],
        })

    rows.sort(key=lambda r: (-r["count"], r["stock"]))
    return rows


def filter_hot(rows):
    """过滤：提及次数 > 3 且动作为买入/持仓。"""
    return [r for r in rows if r["count"] >= HOT_COUNT_MIN and r["action"] in HOT_ACTIONS]


def format_hot_table(rows):
    """生成热点股票关注表（Markdown）。"""
    now = datetime.now(timezone(timedelta(hours=8))).strftime("%H:%M")
    blogger_set = set()
    for r in rows:
        blogger_set.update(r["bloggers"])

    lines = [f"## 🔥 热点股票关注表 ({now})"]
    lines.append(f"> 汇总表淘金 · 筛选条件：提及频次 ≥ 3 且动作为买入/持仓")
    lines.append(f"> 共 {len(rows)} 只热点股 · {len(blogger_set)} 位博主推荐")
    lines.append("")
    lines.append("| 序号 | 股票 | 推荐博主 | 推荐频次 |")
    lines.append("|:---:|:---|:---|:---:|")

    for i, r in enumerate(rows, 1):
        b = r["blogger_str"]
        if len(b) > 28:
            b = b[:26] + "…"
        lines.append(f"| {i} | **{r['stock']}** {r['action_label']} | {b} | 🔥 {r['count']}次 |")

    return "\n".join(lines)


def wrap_collapsible(plain_md):
    """Wrap markdown table in HTML <details> for webchat/heartbeat.
    Extracts the title line as summary, the rest as collapsible content."""
    lines = plain_md.strip().split("\n")
    if not lines:
        return plain_md
    title = lines[0].lstrip("# ")  # "🔥 热点股票关注表 (14:30)"
    summary_parts = []
    body_start = 0
    for i, line in enumerate(lines):
        if line.startswith(">"):
            summary_parts.append(line.lstrip("> "))
        elif line == "":
            continue
        elif not line.startswith(">") and i > 0:
            body_start = i
            break
    summary_suffix = " · ".join(summary_parts) if summary_parts else ""
    summary_text = f"{title} — {summary_suffix}" if summary_suffix else title
    body = "\n".join(lines[body_start:])
    return f"<details>\n<summary>{summary_text}</summary>\n\n{body}\n\n</details>"


def chunk_for_wecom(content, max_bytes=4000):
    """与 aggregate.py 相同的分块逻辑。"""
    if len(content.encode("utf-8")) <= max_bytes:
        return [content]

    lines = content.split("\n")
    title = lines[0]
    summary_lines = [l for l in lines[1:3] if l.startswith(">")]
    table_head = lines[4:6]  # |序号|...|
    data_rows = lines[6:]
    total = len(data_rows)

    chunks = []
    buf = []
    page = 1

    for row in data_rows:
        est = "\n".join([title] + summary_lines + [""] + table_head + buf + [row])
        if len(est.encode("utf-8")) > max_bytes and buf:
            page_indicator = f"| | **--- 第{page}页 / 共{total}只 ---** | |"
            chunks.append("\n".join([title] + summary_lines + [""] + table_head + buf + [page_indicator]))
            buf = [row]
            page += 1
        else:
            buf.append(row)

    if buf:
        page_indicator = f"| | **--- 第{page}页 / 共{total}只 ---** | |"
        chunks.append("\n".join([title] + summary_lines + [""] + table_head + buf + [page_indicator]))

    return chunks


def send_wecom_all(webhook_urls, content):
    """推送至企业微信机器人。"""
    import requests as rq

    chunks = chunk_for_wecom(content)
    if not webhook_urls:
        write_log("hotstocks", "SKIP", "no webhooks configured")
        return

    total_chunks = len(chunks)
    ok_count = 0
    fail_count = 0
    for url in webhook_urls:
        for i, chunk in enumerate(chunks):
            payload = {"msgtype": "markdown", "markdown": {"content": chunk}}
            try:
                r = rq.post(url, json=payload, timeout=10)
                r.raise_for_status()
                j = r.json()
                if j.get("errcode") == 0:
                    ok_count += 1
                    print(f"[wecom-hot] Sent chunk {i+1}/{total_chunks} OK ({url[-12:]})")
                else:
                    fail_count += 1
                    print(f"[wecom-hot] Chunk {i+1}/{total_chunks} Error ({url[-12:]}): {j}")
            except Exception as e:
                fail_count += 1
                print(f"[wecom-hot] Chunk {i+1}/{total_chunks} Failed ({url[-12:]}): {e}")
            if i < len(chunks) - 1:
                time.sleep(0.5)

    status = "OK" if fail_count == 0 else "PARTIAL" if ok_count > 0 else "FAIL"
    s = f"{total_chunks}段 · {ok_count}成功/{fail_count}失败"
    write_log("hotstocks", status, s)


def main():
    dry_run = "--dry" in sys.argv

    rows = aggregate_today()
    if not rows:
        print("NO_DATA")
        return

    hot = filter_hot(rows)
    if not hot:
        msg = f"[hot_stocks] 当日共 {len(rows)} 只股票，热点筛选后无结果"
        print(msg)
        save_pending(msg)
        write_log("hotstocks", "EMPTY", f"{len(rows)}只全量 · 0只满足条件")
        return

    table = format_hot_table(hot)

    # Push plain Markdown to WeCom (WeCom doesn't support HTML)
    if not dry_run:
        config = load_config()
        webhooks = config.get("wecom_webhooks", [])
        if webhooks and config.get("push_enabled", True):
            send_wecom_all(webhooks, table)
        else:
            write_log("hotstocks", "SKIP", "push disabled or no webhooks")

    # Save collapsible version to pending (for webchat/heartbeat)
    collapsible = "--html" in sys.argv or "--collapsible" in sys.argv
    if collapsible:
        save_pending(wrap_collapsible(table))
        print(wrap_collapsible(table))
    else:
        save_pending(table)
        print(table)

    if dry_run:
        print("\n[dry-run] 不推送至 WeCom")


if __name__ == "__main__":
    main()
