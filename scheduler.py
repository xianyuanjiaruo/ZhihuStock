#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scheduler.py — OS 级定时调度入口（脱离 OpenClaw 独立运行）
被 Windows Task Scheduler / Linux cron 调用，自行判断交易时段。

用法：
    python scheduler.py monitor     → 每15分钟（仅交易时段执行）
    python scheduler.py aggregate   → 每1小时（仅交易时段执行）
"""

import os, sys, json, subprocess
from datetime import datetime, timezone, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASE, "config.json")

# 交易时段配置
TRADE_START = 8 * 60       # 08:00（以分钟计）
TRADE_END   = 18 * 60 + 30  # 18:30
TRADE_DAYS  = (0, 1, 2, 3, 4)  # Mon=0 ... Fri=4


def is_trading_time():
    """检查当前是否在交易时段内（周一至周五 8:00~18:30）。"""
    now = datetime.now(timezone(timedelta(hours=8)))
    if now.weekday() not in TRADE_DAYS:
        return False
    minutes = now.hour * 60 + now.minute
    return TRADE_START <= minutes <= TRADE_END


def load_config():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        # backward compat
        if "wecom_webhook" in cfg and "wecom_webhooks" not in cfg:
            cfg["wecom_webhooks"] = [cfg["wecom_webhook"]] if cfg.get("wecom_webhook") else []
        return cfg
    except Exception:
        return {}


def resolve_path(config, key, default_rel):
    """从 config 读取路径，支持相对/绝对。"""
    val = config.get(key, default_rel)
    if os.path.isabs(val):
        return val
    return os.path.normpath(os.path.join(BASE, val))


def main():
    if len(sys.argv) < 2:
        print(f"Usage: python {os.path.basename(__file__)} monitor|aggregate")
        sys.exit(1)

    target = sys.argv[1]
    if target not in ("monitor", "aggregate"):
        print(f"Unknown target: {target}")
        sys.exit(1)

    # ── 时间检查：非交易时段直接退出 ──
    if not is_trading_time():
        return

    config = load_config()
    project_root = resolve_path(config, "project_root", ".")
    pending_dir = resolve_path(config, "pending_dir", "pending")
    venv_python = os.path.join(project_root, "zhihuStock.venv", "Scripts", "python.exe")

    if not os.path.exists(venv_python):
        venv_python = sys.executable  # fallback

    script_map = {
        "monitor":   os.path.join(project_root, "deliver.py"),
        "aggregate": os.path.join(project_root, "aggregate.py"),
    }

    script = script_map[target]
    if not os.path.exists(script):
        print(f"Script not found: {script}")
        sys.exit(1)

    result = subprocess.run(
        [venv_python, script, "--html"],
        capture_output=True, text=True, encoding="utf-8", timeout=300
    )

    stdout = (result.stdout or "").strip()
    stderr = (result.stderr or "").strip()

    if stderr:
        print(f"[stderr] {stderr}", file=sys.stderr)

    if not stdout or stdout in ("NO_NEW", "NO_DATA", ""):
        return

    # Write to pending file
    os.makedirs(pending_dir, exist_ok=True)
    fname = "pending_notify.txt" if target == "monitor" else "pending_aggregate.txt"
    pending_file = os.path.join(pending_dir, fname)
    with open(pending_file, "w", encoding="utf-8") as f:
        f.write(stdout)

    if stdout in ("NO_COOKIES", "NO_USERS", "SESSION_EXPIRED"):
        return

    print(stdout)


if __name__ == "__main__":
    main()
