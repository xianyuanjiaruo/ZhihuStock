# 📈 zhihuStock — 知乎股票博主监控

> 定时抓取知乎博主的实时买卖操作，提取股票关键词，自动推送到企业微信群。

## ✨ 特性

- 🎯 **30+ 博主实时监控** — 文章、想法全量覆盖
- 🔍 **智能关键词提取** — 买入/卖出/持仓/关注自动分类
- ⏰ **交易时段运行** — 周一至周五 08:00~18:30，双休/盘后自动跳过
- 🔁 **15 分钟轮询** — 新帖子最快 15 分钟捕获
- 📊 **每小时汇总** — 当日热点股票排行
- 🤖 **多群推送** — 同时推送到多个企业微信群
- 📝 **完整日志** — 每次推送写入日级别日志

---

## 🚀 快速开始（5 分钟）

### 1. 克隆项目

```bash
git clone https://github.com/yourname/zhihuStock
cd zhihuStock
```

### 2. 安装依赖

```bash
python -m venv zhihuStock.venv
zhihuStock.venv\Scripts\pip install requests
```

### 3. 配置 Webhook

企业微信群 → 群设置 → **群机器人** → 添加机器人 → 复制 Webhook URL

编辑 `config.json`：

```json
{
  "project_root": ".",
  "wecom_webhooks": [
    "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=你的KEY"
  ],
  "push_enabled": true
}
```

### 4. 添加博主

编辑 `users.json`：

```json
{
  "users": [
    { "name": "静枫实盘", "url_token": "1234-95-17-92", "active": true, "priority": true },
    { "name": "踏月留香", "url_token": "86-80-48-55-20", "active": true, "priority": false }
  ]
}
```

`url_token` 是个人主页 URL 末尾的 ID，如 `https://www.zhihu.com/people/1234-95-17-92` → `1234-95-17-92`。

### 5. 获取 Cookie

登录知乎网页版 → 开发者工具导出 Cookie → 保存到 `zhihu_cookies.json`：

```json
{
  "cookies": [
    { "name": "...", "value": "...", "domain": ".zhihu.com" }
  ]
}
```

### 6. ✅ 启动！

**方式 A：便携启动器（推荐 🏆）**

**换机迁移首选**——自动检测 Python、创建虚拟环境、安装依赖：

```bash
startup.bat         # 交互菜单
python startup.py   # 同上（带颜色高亮）
```

子命令（无需菜单，一键直跑）：

```bash
python startup.py full       # 检测 + 推送 + 汇总
python startup.py monitor     # 仅监控
python startup.py aggregate   # 仅汇总
python startup.py hot         # 热点股票榜
python startup.py setup       # 环境诊断
python startup.py check       # 快速检测环境
```

**方式 B：安装定时任务（一劳永逸）**

```bash
# 右键 → 管理员运行
install_scheduler.bat
```

搞定，此后每天自动轮询。

**方式 C：每日手动启动**

```bash
start.bat
```

会自动检测最新博文 + 生成当日汇总表。

**方式 D：手动测试**

```bash
run_monitor.bat      # 仅检测
run_deliver.bat      # 检测 + 推送到企微
run_aggregate.bat    # 生成汇总表
```

---

## 📦 目录结构

```
zhihuStock/
│
├── 📄 config.json            # 核心配置（关键词、webhook、路径）
├── 📄 users.json             # 博主名单
├── 📄 zhihu_cookies.json     # 知乎登录态（需手动导出）
├── 📄 monitor_state.json     # 去重状态（自动维护）
│
├── 🐍 monitor.py             # 核心：API抓取 + 股票提取
├── 🐍 deliver.py             # 推送封装（monitor + WeCom）
├── 🐍 aggregate.py           # 当日汇总表生成
├── 🐍 cron_runner.py         # OpenClaw 调度入口（自定位）
├── 🐍 scheduler.py           # OS 级调度入口（含交易时段判断）
├── 🐍 setup.py               # 环境检查 + 配置向导
│
├── 📦 zhihuStock.venv/       # Python 虚拟环境（用户创建）
├── 📁 pending/               # 通知文件（告警/汇总）
├── 📁 wecomlog/              # 推送日志（按日分文件）
│
├── 🪟 install_scheduler.bat  # 一键安装定时任务（管理员）
├── 🪟 uninstall_scheduler.bat# 一键卸载定时任务
├── 🪟 start.bat              # 每日一键：检测 + 汇总
├── 🪟 run_monitor.bat        # 手动：检测
├── 🪟 run_aggregate.bat      # 手动：汇总
├── 🪟 run_deliver.bat        # 手动：推送
└── 📖 README.md
```

---

## ⏱ 定时调度

### 方式 A：Windows Task Scheduler（推荐 🏆）

**无需任何第三方依赖**，使用操作系统自带计划任务：

```bash
# 管理员权限运行
install_scheduler.bat
```

| 任务名 | 频率 | 运行时段 |
|--------|------|----------|
| `zhihuStock-monitor` | 每 **15 分钟** | 周一至周五 08:00~18:30 |
| `zhihuStock-aggregate` | 每 **1 小时** | 周一至周五 08:00~18:30 |

**原理：** `scheduler.py` 每次被调用时先判断当前时间是否在交易时段内，非交易时段立即静默退出，完全不影响系统资源。

卸载：

```bash
uninstall_scheduler.bat
```

### 方式 B：OpenClaw Cron（高级用户）

运行 `setup.py` 获取完整配置输出，自行创建 cron 任务。

---

## 🔄 换机迁移

```bash
# 1) 复制整个 zhihuStock 目录到新机器
# 2) 双击 startup.bat，或用命令行运行：
       python startup.py
#    自动检测 Python、重建虚拟环境、安装依赖
# 3) 选择菜单中「环境诊断」确认一切 OK
# 4) 若 Cookie 过期，重新导出
# 5) 安装定时任务：菜单选项 5，或管理员运行
       install_scheduler.bat
```

> **便携启动器（startup.bat / startup.py）设计理念：**
> - 换机后只需复制目录 + 双击运行，其余全部自动完成
> - 自动检测 Python 安装路径（PATH / 常见安装目录）
> - 虚拟环境指向的 Python 路径变更后自动重建
> - 运行时无任何外部依赖（仅调用系统资源）

---

## 🔑 关键词配置

编辑 `config.json` 的 `keywords` 字段，修改后**即时生效**，无需重启。

| 分类 | 匹配行为 | 示例关键词 |
|------|----------|-----------|
| 📗 **买入** | 关键词后的文本提取股票名 | `买入:` `加仓:` `上车` `新进:` |
| 📕 **卖出** | 同上 | `卖出:` `减仓:` `出货` `下车` |
| 📘 **持仓** | 同上 | `持有:` `格局` |
| ⚪ **空仓** | 仅标记状态，不提取股票 | `空仓` |
| 👀 **关注** | 同上 | `关注:` `留意:` `今日早盘` |

**关键词规则：**
- 带 `:` → 精确匹配，提取冒号后的内容
- 不带 `:` → 全文范围内出现即匹配

---

## 📊 推送日志

```
wecomlog/2026-05-16.log
[08:30:00] [aggregate] [OK]  5只个股 · 共3位博主 · 2成功/0失败
[08:45:00] [monitor]   [OK]  2位博主 · 3条新发现 · 1成功/0失败
[09:00:00] [monitor]   [SKIP] no webhooks configured
```

---

## ❓ 常见问题

**Q: 需要全天开着电脑吗？**
不需要。`scheduler.py` 运行一次只需几秒，完成后立即退出。

**Q: 非交易时段会误报吗？**
不会。`scheduler.py` 内置时间判断，非交易时段直接 exit，零开销。

**Q: 支持的 Python 版本？**
Python 3.8+。

**Q: 可以在 Linux/Mac 上用吗？**
可以。依赖只有 `requests`，用系统 cron 或 systemd timer 替代 Task Scheduler 即可。

**Q: cookie 过期了怎么办？**
重新从知乎导出 Cookie 覆盖 `zhihu_cookies.json` 即可，无需重启。
