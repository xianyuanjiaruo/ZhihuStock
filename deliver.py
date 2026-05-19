#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
deliver.py — Cron delivery wrapper for zhihuStock monitor.
Reads config.json for WeCom webhook, pushes new findings to WeCom.
Also writes to pending_notify.txt for heartbeat fallback.
"""

import subprocess, sys, os, json
from datetime import datetime, timezone, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
MONITOR = os.path.join(BASE, "monitor.py")
CONFIG_FILE = os.path.join(BASE, "config.json")
PENDING_DIR = os.path.join(BASE, "pending")
PENDING_FILE = os.path.join(PENDING_DIR, "pending_notify.txt")
LOG_DIR = os.path.join(BASE, "wecomlog")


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


def save_pending(content):
    try:
        os.makedirs(PENDING_DIR, exist_ok=True)
        with open(PENDING_FILE, "w", encoding="utf-8") as f:
            f.write(content)
    except Exception as e:
        print(f"[warn] pending file: {e}")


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


def format_markdown(findings):
    """Format monitor output into WeCom markdown."""
    now = datetime.now(timezone(timedelta(hours=8))).strftime("%m-%d %H:%M")
    lines = findings.strip().split("\n")
    md = f"## \U0001f4ca 知乎股票监控 ({now})\n"
    for line in lines:
        line = line.strip()
        if not line:
            md += "\n"
        elif line.startswith("---"):
            md += f"---\n> {line.strip('- ')}"
        elif line.startswith("[") and "]" in line:
            md += f"\n**{line}**\n"
        elif line.startswith("\U0001f4d7"):
            md += f"> \U0001f7e2 **{line}**\n"
        elif line.startswith("\U0001f4d5"):
            md += f"> \U0001f534 **{line}**\n"
        elif line.startswith("\U0001f4d8"):
            md += f"> \U0001f535 **{line}**\n"
        elif line.startswith("\U0001f440"):
            md += f"> \U0001f440 {line}\n"
        elif line.startswith("  "):
            md += f"> {line.strip()}\n"
        else:
            md += f"{line}\n"
    return md


def send_wecom_all(webhook_urls, findings):
    """Send formatted markdown to all WeCom bots."""
    md = format_markdown(findings)
    payload = {"msgtype": "markdown", "markdown": {"content": md}}

    if not webhook_urls:
        write_log("monitor", "SKIP", "no webhooks configured")
        return

    ok_count = 0
    fail_count = 0
    for url in webhook_urls:
        try:
            import requests
            r = requests.post(url, json=payload, timeout=10)
            r.raise_for_status()
            result = r.json()
            if result.get("errcode") != 0:
                print(f"[wecom] Error ({url[-12:]}): {result}")
                fail_count += 1
            else:
                ok_count += 1
                print(f"[wecom] Sent OK ({url[-12:]})")
        except Exception as e:
            print(f"[wecom] Failed ({url[-12:]}): {e}")
            fail_count += 1

    status = "OK" if fail_count == 0 else "PARTIAL" if ok_count > 0 else "FAIL"
    summary = summary_from_findings(findings)
    write_log("monitor", status, f"{summary} · {ok_count}成功/{fail_count}失败")


def handle_output(output):
    if output in ("NO_NEW", ""):
        return

    if output in ("NO_COOKIES", "NO_USERS", "SESSION_EXPIRED"):
        print(output)
        return

    if output.startswith("[Error]") or output.startswith("ERROR:"):
        print(output[:200])
        return

    now = datetime.now(timezone(timedelta(hours=8))).strftime("%m-%d %H:%M")
    save_pending(output)

    print(f"\U0001f4ca Zhihu Stock Monitor ({now})")
    print(output)
    print(f"\n--- source: users.json ---")

    config = load_config()
    webhooks = config.get("wecom_webhooks", [])
    if webhooks and config.get("push_enabled", True):
        send_wecom_all(webhooks, output)
    else:
        write_log("monitor", "SKIP", "push disabled or no webhooks")


def summary_from_findings(findings):
    """Extract a brief one-line summary from monitor output."""
    lines = findings.strip().split("\n")
    count_line = next((l for l in lines if l.startswith("---")), "")
    count = count_line.strip("- ").replace("条新发现", "").strip() if count_line else "?"
    bloggers = []
    for l in lines:
        if l.startswith("["):
            name = l.split("]")[0].lstrip("[★ ")
            if name not in bloggers:
                bloggers.append(name)
    return f"{len(bloggers)}位博主 · {count}条新发现"


def main():
    result = subprocess.run(
        [sys.executable, MONITOR],
        capture_output=True, text=True, encoding="utf-8", timeout=300
    )
    stderr = (result.stderr or "").strip()
    if stderr:
        print(f"[stderr] {stderr}", file=sys.stderr)
    handle_output((result.stdout or "").strip())


if __name__ == "__main__":
    main()
