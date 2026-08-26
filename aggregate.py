#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
aggregate.py — Hourly summary of today's stock picks.
Reads monitor_state.json, aggregates by stock, outputs table.
"""

import json, os, sys
from datetime import datetime, timezone, timedelta
from collections import defaultdict

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(BASE, "monitor_state.json")
CONFIG_FILE = os.path.join(BASE, "config.json")
LOG_DIR = os.path.join(BASE, "wecomlog")

CAT_PRIORITY = {"买入": 4, "卖出": 4, "空仓": 3, "持仓": 2, "关注": 1}
LABELS = {"买入": "📗买入", "卖出": "📕卖出", "持仓": "📘持仓", "空仓": "⚪空仓", "关注": "👀关注"}


def load_config():
    if not os.path.exists(CONFIG_FILE):
        return {"wecom_webhooks": [], "push_enabled": False}
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        # backward compat: single wecom_webhook → list
        if "wecom_webhook" in cfg and "wecom_webhooks" not in cfg:
            cfg["wecom_webhooks"] = [cfg["wecom_webhook"]] if cfg.get("wecom_webhook") else []
        return cfg
    except Exception:
        return {"wecom_webhooks": [], "push_enabled": False}


def aggregate_today():
    if not os.path.exists(STATE_FILE):
        return []

    with open(STATE_FILE, "r", encoding="utf-8") as f:
        state = json.load(f)

    today = state.get("today", "")
    if today != datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d"):
        return []

    seen = state.get("seen", {})
    stock_data = defaultdict(lambda: {"actions": defaultdict(list), "users": set(), "count": 0, "last_seen": 0})

    for key, entry in seen.items():
        if ":" not in key:
            continue
        user_name = key.split(":", 1)[0]
        stocks = entry.get("stocks", {})
        created = entry.get("created", 0)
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
                sd["last_seen"] = max(sd["last_seen"], created)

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


def format_table(rows):
    """Markdown table with stats."""
    now = datetime.now(timezone(timedelta(hours=8))).strftime("%H:%M")
    blogger_set = set()
    for r in rows:
        blogger_set.update(r["bloggers"])

    lines = [f"## 📊 今日股票汇总 ({now})"]
    lines.append(f"> 共 {len(rows)} 只个股 · {len(blogger_set)} 位博主 · 按热度排序")
    lines.append("")
    lines.append("| 序号 | 股票 | 操作 | 推荐博主 | 提及 |")
    lines.append("|:---:|:---|:---:|:---|:---:|")

    for i, r in enumerate(rows, 1):
        b = r["blogger_str"]
        if len(b) > 28:
            b = b[:26] + "…"
        lines.append(f"| {i} | **{r['stock']}** | {r['action_label']} | {b} | {r['count']} |")

    return "\n".join(lines)


def write_log(entry_type, status, summary):
    """Append a log entry to daily log file in wecomlog/."""
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        now = datetime.now(timezone(timedelta(hours=8)))
        log_file = os.path.join(LOG_DIR, f"{now.strftime('%Y-%m-%d')}.log")
        ts = now.strftime("%H:%M:%S")
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] [{entry_type}] [{status}] {summary}\n")
    except Exception as e:
        print(f"[warn] write_log: {e}")


def wrap_collapsible(plain_md):
    """Wrap markdown table in HTML <details> for webchat/heartbeat.
    Extracts the title line as summary, the rest as collapsible content."""
    lines = plain_md.strip().split("\n")
    if not lines:
        return plain_md
    title = lines[0].lstrip("# ")  # "📊 今日股票汇总 (14:30)"
    # Collect summary lines (lines starting with >)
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
    """Split aggregate table into chunks, each under max_bytes (WeCom 4096 limit).
    Returns list of markdown strings. Each chunk includes title + summary + page indicator."""
    if len(content.encode("utf-8")) <= max_bytes:
        return [content]

    lines = content.split("\n")
    # Fixed header: title, summary, empty line
    title = lines[0]
    summary = lines[1] if len(lines) > 1 else ""
    # table header + separator
    table_head = lines[3:5]  # |序号|股票|...|  and  |:---:|...|
    data_rows = lines[5:]  # actual data rows
    total = len(data_rows)

    chunks = []
    buf = []
    page = 1

    for row in data_rows:
        row_bytes = len(("\n".join(buf + [row])).encode("utf-8"))
        # Estimate full page: title + summary + table_head + buf + row + page indicator
        est_header = "\n".join([title, summary, ""] + table_head)
        est_page = f"| | **--- 第{page}页 ---** | | |"
        est_full = est_header + "\n" + "\n".join(buf + [row]) + "\n" + est_page
        if len(est_full.encode("utf-8")) > max_bytes and buf:
            # flush current page
            page_indicator = f"| | **--- 第{page}页 / 共{total}只 ---** | | |"
            chunks.append("\n".join([title, summary, ""] + table_head + buf + [page_indicator]))
            buf = [row]
            page += 1
        else:
            buf.append(row)

    # flush last page
    if buf:
        page_indicator = f"| | **--- 第{page}页 / 共{total}只 ---** | | |"
        chunks.append("\n".join([title, summary, ""] + table_head + buf + [page_indicator]))

    return chunks


def send_wecom_all(webhook_urls, content):
    """Send aggregate table to all WeCom bots, splitting into chunks if needed."""
    from requests import post as rpost
    import time

    chunks = chunk_for_wecom(content)

    if not webhook_urls:
        write_log("aggregate", "SKIP", "no webhooks configured")
        return

    total_chunks = len(chunks)
    ok_count = 0
    fail_count = 0
    for url in webhook_urls:
        for i, chunk in enumerate(chunks):
            payload = {"msgtype": "markdown", "markdown": {"content": chunk}}
            try:
                r = rpost(url, json=payload, timeout=10)
                r.raise_for_status()
                j = r.json()
                if j.get("errcode") == 0:
                    ok_count += 1
                    print(f"[wecom-agg] Sent chunk {i+1}/{total_chunks} OK ({url[-12:]})")
                else:
                    fail_count += 1
                    print(f"[wecom-agg] Chunk {i+1}/{total_chunks} Error ({url[-12:]}): {j}")
            except Exception as e:
                fail_count += 1
                print(f"[wecom-agg] Chunk {i+1}/{total_chunks} Failed ({url[-12:]}): {e}")
            # rate limit: brief pause between chunks
            if i < len(chunks) - 1:
                time.sleep(0.5)

    status = "OK" if fail_count == 0 else "PARTIAL" if ok_count > 0 else "FAIL"
    s = summary_from_table(content)
    write_log("aggregate", status, f"{s} · {total_chunks}段 · {ok_count}成功/{fail_count}失败")


def main():
    rows = aggregate_today()
    if not rows:
        print("NO_DATA")
        return

    table = format_table(rows)

    # Push plain Markdown to WeCom (WeCom doesn't support HTML tags)
    config = load_config()
    webhooks = config.get("wecom_webhooks", [])
    if webhooks and config.get("push_enabled", True):
        send_wecom_all(webhooks, table)
    else:
        write_log("aggregate", "SKIP", "push disabled or no webhooks")

    # Output collapsible version to stdout (for pending file → webchat)
    collapsible = "--html" in sys.argv or "--collapsible" in sys.argv
    if collapsible:
        print(wrap_collapsible(table))
    else:
        print(table)


def summary_from_table(content):
    """Extract brief summary from aggregate table."""
    lines = content.split("\n")
    header = next((l for l in lines if l.startswith(">")), "")
    table_rows = [l for l in lines if l.startswith("|") and "**" in l]
    return f"{len(table_rows)}只个股 · {header.strip('> ')}" if table_rows else content[:50]


if __name__ == "__main__":
    main()
