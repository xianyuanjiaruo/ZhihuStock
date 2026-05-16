#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
aggregate.py — Hourly summary of today's stock picks.
Reads monitor_state.json, aggregates by stock, outputs table.
"""

import json, os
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


def send_wecom_all(webhook_urls, content):
    """Send aggregate table to all WeCom bots."""
    from requests import post as rpost
    payload = {"msgtype": "markdown", "markdown": {"content": content}}

    if not webhook_urls:
        write_log("aggregate", "SKIP", "no webhooks configured")
        return

    ok_count = 0
    fail_count = 0
    for url in webhook_urls:
        try:
            r = rpost(url, json=payload, timeout=10)
            r.raise_for_status()
            j = r.json()
            if j.get("errcode") == 0:
                ok_count += 1
                print(f"[wecom-agg] Sent OK ({url[-12:]})")
            else:
                fail_count += 1
                print(f"[wecom-agg] Error ({url[-12:]}): {j}")
        except Exception as e:
            fail_count += 1
            print(f"[wecom-agg] Failed ({url[-12:]}): {e}")

    status = "OK" if fail_count == 0 else "PARTIAL" if ok_count > 0 else "FAIL"
    s = summary_from_table(content)
    write_log("aggregate", status, f"{s} · {ok_count}成功/{fail_count}失败")


def main():
    rows = aggregate_today()
    if not rows:
        print("NO_DATA")
        return

    table = format_table(rows)
    print(table)

    # Push to WeCom if configured
    config = load_config()
    webhooks = config.get("wecom_webhooks", [])
    if webhooks and config.get("push_enabled", True):
        send_wecom_all(webhooks, table)
    else:
        write_log("aggregate", "SKIP", "push disabled or no webhooks")


def summary_from_table(content):
    """Extract brief summary from aggregate table."""
    lines = content.split("\n")
    header = next((l for l in lines if l.startswith(">")), "")
    table_rows = [l for l in lines if l.startswith("|") and "**" in l]
    return f"{len(table_rows)}只个股 · {header.strip('> ')}" if table_rows else content[:50]


if __name__ == "__main__":
    main()
