#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cron_runner.py — Cron entry point for zhihuStock.
Self-locating, reads all paths from config.json.
Cron job only needs to call this one script.
Usage:
    python cron_runner.py monitor       → runs deliver.py
    python cron_runner.py aggregate     → runs aggregate.py
    python cron_runner.py hot_stocks    → runs hot_stocks.py
    python cron_runner.py daily_review  → runs daily_review.py
"""

import os, sys, json, subprocess

BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASE, "config.json")


def load_config():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def main():
    target = sys.argv[1] if len(sys.argv) > 1 else ""

    config = load_config()
    project_root = config.get("project_root", BASE)

    # If project_root is relative, resolve against BASE
    if not os.path.isabs(project_root):
        project_root = os.path.normpath(os.path.join(BASE, project_root))

    # Resolve pending_dir
    pending_dir = config.get("pending_dir", os.path.join(project_root, "pending"))
    if not os.path.isabs(pending_dir):
        pending_dir = os.path.normpath(os.path.join(project_root, pending_dir))

    script_map = {
        "monitor":    os.path.join(project_root, "deliver.py"),
        "aggregate":  os.path.join(project_root, "aggregate.py"),
        "hot_stocks": os.path.join(project_root, "hot_stocks.py"),
        "daily_review": os.path.join(project_root, "daily_review.py"),
    }

    script = script_map.get(target)
    if not script:
        print(f"Usage: python {os.path.basename(__file__)} monitor|aggregate")
        sys.exit(1)

    venv_python = os.path.join(project_root, "zhihuStock.venv", "Scripts", "python.exe")
    if not os.path.exists(venv_python):
        venv_python = sys.executable  # fallback to system python

    result = subprocess.run(
        [venv_python, script, "--html"],
        capture_output=True, text=True, encoding="utf-8", timeout=300
    )

    stdout = (result.stdout or "").strip()
    stderr = (result.stderr or "").strip()

    if stderr:
        print(f"[stderr] {stderr}", file=sys.stderr)

    if not stdout or stdout in ("NO_NEW", "NO_DATA", ""):
        print("NO_NEW_DATA")
        return

    if stdout in ("NO_COOKIES", "NO_USERS", "SESSION_EXPIRED",
                  "ERROR:") or stdout.startswith("[Error]"):
        # Write error to pending
        os.makedirs(pending_dir, exist_ok=True)
        pending_file = os.path.join(pending_dir, "pending_notify.txt" if target == "monitor" else "pending_hot_stocks.txt" if target == "hot_stocks" else "pending_aggregate.txt")
        with open(pending_file, "w", encoding="utf-8") as f:
            f.write(stdout)
        return

    # Has content — write to pending
    os.makedirs(pending_dir, exist_ok=True)
    if target == "monitor":
        pending_file = os.path.join(pending_dir, "pending_notify.txt")
    elif target == "hot_stocks":
        pending_file = os.path.join(pending_dir, "pending_hot_stocks.txt")
    else:
        pending_file = os.path.join(pending_dir, "pending_aggregate.txt")

    with open(pending_file, "w", encoding="utf-8") as f:
        f.write(stdout)

    print(stdout)


if __name__ == "__main__":
    main()
