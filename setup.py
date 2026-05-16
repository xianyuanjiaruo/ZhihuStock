#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
setup.py — zhihuStock 环境检查与配置向导
首次使用或换机后运行，自动检测环境并输出配置说明。
"""

import os, sys, json, subprocess

BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASE, "config.json")
USERS_FILE = os.path.join(BASE, "users.json")
COOKIE_FILE = os.path.join(BASE, "zhihu_cookies.json")
VENV_DIR = os.path.join(BASE, "zhihuStock.venv")
VENV_PYTHON = os.path.join(VENV_DIR, "Scripts", "python.exe")
PENDING_DIR = os.path.join(BASE, "pending")
LOG_DIR = os.path.join(BASE, "wecomlog")


def section(title):
    print()
    print("=" * 60)
    print(f"  {title}")
    print("=" * 60)


def check(ok, msg, hint=""):
    icon = "✅" if ok else "❌"
    print(f"  {icon} {msg}")
    if not ok and hint:
        print(f"     → {hint}")
    return ok


def main():
    print()
    print("  ╔══════════════════════════════════════════╗")
    print("  ║     zhihuStock — 知乎股票监控环境检查    ║")
    print("  ╚══════════════════════════════════════════╝")
    print(f"  项目路径: {BASE}")
    print(f"  时间: {__import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M')}")

    all_ok = True

    # ── 1. 项目完整性 ──
    section("1. 项目文件完整性")

    required = ["monitor.py", "aggregate.py", "deliver.py", "cron_runner.py",
                "config.json", "users.json"]
    for f in required:
        p = os.path.join(BASE, f)
        all_ok &= check(os.path.exists(p), f, "文件缺失")

    # ── 2. Python 环境 ──
    section("2. Python 虚拟环境")

    venv_ok = os.path.exists(VENV_PYTHON)
    all_ok &= check(venv_ok, f"虚拟环境: {VENV_DIR}", "运行: python -m venv zhihuStock.venv")

    if venv_ok:
        try:
            r = subprocess.run([VENV_PYTHON, "-c", "import requests; print(requests.__version__)"],
                               capture_output=True, text=True, timeout=10)
            dep_ok = r.returncode == 0
            all_ok &= check(dep_ok, f"依赖 requests: {r.stdout.strip() or '未安装'}",
                            "运行: zhihuStock.venv\\Scripts\\pip install requests")
        except Exception as e:
            all_ok &= check(False, f"依赖检查失败: {e}")

    # ── 3. config.json ──
    section("3. 配置文件 config.json")

    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception as e:
        all_ok &= check(False, f"config.json 无法解析: {e}")
        cfg = {}

    project_root = cfg.get("project_root", ".")
    if not os.path.isabs(project_root):
        project_root = os.path.normpath(os.path.join(BASE, project_root))
    pr_ok = os.path.exists(project_root)
    all_ok &= check(pr_ok, f"project_root: {project_root} (配置: {cfg.get('project_root', '.')})",
                    "新机器上请修改 config.json 中的 project_root")

    wecom_hooks = cfg.get("wecom_webhooks", [])
    all_ok &= check(len(wecom_hooks) > 0, f"企微 webhook: {len(wecom_hooks)} 个",
                    "前往企业微信群 → 群机器人 → 添加，获取 webhook URL")

    push_enabled = cfg.get("push_enabled", True)
    check(push_enabled, f"推送开关: {'开启' if push_enabled else '关闭'}",
          "如需开启，设置 push_enabled: true")

    kw_count = sum(len(v) for v in cfg.get("keywords", {}).values())
    all_ok &= check(kw_count > 0, f"触发关键词: {kw_count} 个", "如缺少关键词，检查 keywords 配置")

    # ── 4. users.json ──
    section("4. 博主列表 users.json")

    try:
        with open(USERS_FILE, "r", encoding="utf-8") as f:
            users_data = json.load(f)
        users = [u for u in users_data.get("users", []) if u.get("active", True)]
        all_ok &= check(len(users) > 0, f"监控博主: {len(users)} 人",
                        "如列表为空，请添加博主到 users.json")
        for u in users:
            prio = "★" if u.get("priority") else " "
            print(f"     [{prio}] {u['name']} → {u.get('url_token', '?')}")
    except Exception as e:
        all_ok &= check(False, f"users.json 无法解析: {e}")

    # ── 5. Cookie ──
    section("5. 知乎 Cookie")

    cookie_ok = os.path.exists(COOKIE_FILE)
    all_ok &= check(cookie_ok, "zhihu_cookies.json",
                    "请手动登录知乎后导出 Cookie 到该文件")
    if cookie_ok:
        try:
            with open(COOKIE_FILE, "r", encoding="utf-8") as f:
                cd = json.load(f)
            cookies = [c for c in cd.get("cookies", []) if "zhihu.com" in c.get("domain", "")]
            check(len(cookies) > 0, f"有效 Cookie: {len(cookies)} 条",
                  "确保包含 domain 为 .zhihu.com 的 Cookie")
        except Exception as e:
            check(False, f"Cookie 文件解析失败: {e}")

    # ── 6. 目录结构 ──
    section("6. 运行时目录")

    dirs = {"pending/": PENDING_DIR, "wecomlog/": LOG_DIR}
    for name, path in dirs.items():
        try:
            os.makedirs(path, exist_ok=True)
            check(True, f"{name} → {path}")
        except Exception as e:
            check(False, f"{name}: {e}")

    # ── 7. Cron 任务配置输出 ──
    section("7. Cron 任务配置 (OpenClaw)")

    print()
    print("  在 OpenClaw 中创建以下两个 cron 任务：")
    print()

    print(f"  ┌─ 任务 1: zhihu-stock-monitor")
    print(f"  │  调度: 0,15,30,45 8-18 * * 1-5")
    print(f"  │  时区: Asia/Shanghai")
    print(f"  │  类型: agentTurn (isolated)")
    print(f"  │  消息:")
    print(f"  │")
    print(f"  │  Run: {os.path.join(BASE, 'zhihuStock.venv', 'Scripts', 'python.exe')} {os.path.join(BASE, 'cron_runner.py')} monitor.")
    print(f"  │  Read the output. If no output, do nothing.")
    print(f"  │  If output is NO_COOKIES or NO_USERS or SESSION_EXPIRED,")
    print(f"  │    write it to {os.path.join(PENDING_DIR, 'pending_notify.txt')} using exec.")
    print(f"  │  If there's other output, also write to pending_notify.txt.")
    print(f"  └────────────────────────────────────────────────────")
    print()
    print(f"  ┌─ 任务 2: zhihu-stock-aggregate")
    print(f"  │  调度: 30 8-18 * * 1-5")
    print(f"  │  时区: Asia/Shanghai")
    print(f"  │  类型: agentTurn (isolated)")
    print(f"  │  消息:")
    print(f"  │")
    print(f"  │  Run: {os.path.join(BASE, 'zhihuStock.venv', 'Scripts', 'python.exe')} {os.path.join(BASE, 'cron_runner.py')} aggregate.")
    print(f"  │  Read the output. If output is NO_DATA, do nothing.")
    print(f"  │  If there is output, write it to {os.path.join(PENDING_DIR, 'pending_aggregate.txt')} using exec.")
    print(f"  └────────────────────────────────────────────────────")

    # ── 8. HEARTBEAT.md 配置 ──
    section("8. HEARTBEAT.md 配置")

    print()
    print("  在 OpenClaw 的 HEARTBEAT.md 中添加以下内容：")
    print()

    print("  ```markdown")
    print(f"  - Check the project's pending/ dir for Zhihu stock monitor notifications")
    print(f"    - `{os.path.join(PENDING_DIR, 'pending_notify.txt')}` — individual findings")
    print(f"    - If file exists with content (not just whitespace):")
    print(f"      1. Read content")
    print(f"      2. If content starts with \"SESSION_EXPIRED\": Tell user Zhihu login expired, provide re-login instructions")
    print(f"      3. Otherwise: Format and deliver as stock monitor report")
    print(f"      4. Delete the file after reading")
    print(f"  - Check `{os.path.join(PENDING_DIR, 'pending_aggregate.txt')}` for pending Zhihu stock summary")
    print(f"    - If file exists with content:")
    print(f"      1. Read and deliver as aggregate report")
    print(f"      2. Delete the file after reading")
    print("  ```")

    # ── 9. 快速测试 ──
    section("9. 快速功能测试")

    test_ok = True
    if venv_ok and cookie_ok:
        try:
            r = subprocess.run(
                [VENV_PYTHON, os.path.join(BASE, "monitor.py")],
                capture_output=True, text=True, encoding="utf-8", timeout=30
            )
            out = (r.stdout or "").strip()
            stderr = (r.stderr or "").strip()
            if out == "NO_COOKIES":
                test_ok &= check(False, "快速测试: Cookie 无效",
                                 "请检查 zhihu_cookies.json 格式")
            elif out == "SESSION_EXPIRED":
                test_ok &= check(False, "快速测试: Cookie 过期",
                                 "请重新登录知乎并导出 Cookie")
            elif out == "NO_USERS":
                test_ok &= check(False, "快速测试: 无监控用户",
                                 "请检查 users.json")
            elif out == "NO_NEW":
                test_ok &= check(True, "快速测试: 运行正常 (暂无新内容)")
            elif out:
                preview = out[:80].replace("\n", " ")
                test_ok &= check(True, f"快速测试: 抓取成功 ({preview}...)")
            else:
                test_ok &= check(True, "快速测试: 运行完成")
            if stderr:
                print(f"     ⚠ stderr: {stderr[:200]}")
        except subprocess.TimeoutExpired:
            test_ok &= check(False, "快速测试: 超时 (30s)",
                             "网络问题或知乎 API 响应慢")
        except Exception as e:
            test_ok &= check(False, f"快速测试: 异常: {e}")

    # ── 总结 ──
    section("检查结果")

    all_ok_all = all_ok and test_ok

    if all_ok_all:
        print("  ✅ 所有项目检查通过！")
    else:
        if not all_ok:
            print("  ⚠ 存在基础配置未通过项")
        if not test_ok:
            print("  ⚠ 快速测试未通过（不影响正常使用）")

    print()
    print("  接下来:")
    print("  1. 按上方说明创建 OpenClaw cron 任务（参考第7节）")
    print("  2. 更新 HEARTBEAT.md 中的心跳检测内容（参考第8节）")
    print("  3. 等待下次轮询自动运行")
    print()
    print("  手动运行测试:")
    print(f"    {os.path.join(VENV_DIR, 'Scripts', 'python.exe')} {os.path.join(BASE, 'monitor.py')}")
    print(f"    {os.path.join(VENV_DIR, 'Scripts', 'python.exe')} {os.path.join(BASE, 'deliver.py')}")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
