#!/usr/bin/env python3
"""
Generate canvas HTML with ALL today's stock findings from monitor_state.json.
Run periodically (via cron) to refresh.
"""
import json, os, sys
from datetime import datetime, timezone, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
CANVAS_DIR = r"H:\openclaw\data\canvas\zhihu-findings"
CANVAS_HTML = os.path.join(CANVAS_DIR, "index.html")
STATE_FILE = os.path.join(BASE, "monitor_state.json")

CAT_MAP = {
    "买入": {"emoji": "📗", "css": "tag-buy"},
    "卖出": {"emoji": "📕", "css": "tag-sell"},
    "持仓": {"emoji": "📘", "css": "tag-hold"},
    "空仓": {"emoji": "⚪", "css": "tag-empty"},
    "关注": {"emoji": "👀", "css": "tag-watch"},
}


def collect_findings():
    """Read monitor_state.json and extract today's findings."""
    if not os.path.exists(STATE_FILE):
        print("NO_STATE_FILE")
        return None

    with open(STATE_FILE, "r", encoding="utf-8") as f:
        state = json.load(f)

    today = state.get("today", "")
    now = datetime.now(timezone(timedelta(hours=8)))
    if today != now.strftime("%Y-%m-%d"):
        return None

    seen = state.get("seen", {})
    items = []
    for key, entry in seen.items():
        if ":" not in key:
            continue
        user_name = key.split(":", 1)[0]
        entry_type = entry.get("type", "pin")
        title = entry.get("title", "")
        created = entry.get("created", 0)
        priority = entry.get("priority", False)
        stocks = entry.get("stocks", {})
        has_stocks = entry.get("has_stocks", False)

        # Convert timestamp to time string
        time_str = ""
        if created:
            dt = datetime.fromtimestamp(created, tz=timezone(timedelta(hours=8)))
            time_str = dt.strftime("%H:%M")

        # Parse stocks from categorized dict
        stock_items = []
        if has_stocks and isinstance(stocks, dict):
            for cat, names in stocks.items():
                if not isinstance(names, list):
                    continue
                for name in names:
                    if name == "空仓":
                        stock_items.append({"name": name, "cat": cat})
                    else:
                        stock_items.append({"name": name, "cat": cat})

        items.append({
            "author": user_name,
            "type": entry_type,
            "priority": priority,
            "time": time_str,
            "title": title[:80],
            "stocks": stock_items,
            "created": created,
        })

    # Sort by time (newest first)
    items.sort(key=lambda x: x["created"], reverse=True)

    # Stats
    unique_stocks = set()
    for item in items:
        for s in item["stocks"]:
            unique_stocks.add(s["name"])
    stats = {
        "total": len(items),
        "users": len(set(i["author"] for i in items)),
        "stocks": len(unique_stocks),
    }

    return {
        "items": items,
        "stats": stats,
        "updated": now.strftime("%Y-%m-%d %H:%M:%S"),
        "date": today,
    }


def build_html(data):
    """Build self-contained HTML with data embedded as JSON."""
    data_json = json.dumps(data, ensure_ascii=False)

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>知乎监控 · 今日发现</title>
<style>
:root {{
  --bg: #0f172a; --card: #1e293b; --border: #334155;
  --text: #e2e8f0; --dim: #94a3b8;
  --accent: #3b82f6; --green: #22c55e; --red: #ef4444;
}}
* {{ margin:0; padding:0; box-sizing:border-box; }}
body {{
  font-family: -apple-system, 'Microsoft YaHei', sans-serif;
  background: var(--bg); color: var(--text);
  padding: 12px; font-size: 13px; min-height: 100vh;
}}
h1 {{ font-size:16px; font-weight:600; margin-bottom:4px; }}
#meta {{ font-size:11px; color:var(--dim); margin-bottom:10px; }}
#stats {{ display:flex; gap:8px; margin-bottom:10px; flex-wrap:wrap; }}
.stat {{
  padding:4px 10px; border-radius:6px; font-size:11px;
  background:var(--card); border:1px solid var(--border);
}}
#findings-list {{ display:flex; flex-direction:column; gap:8px; }}
.card-body {{
  background:var(--card); border:1px solid var(--border);
  border-radius:10px; padding:10px 12px;
}}
.card-body:hover {{ border-color:var(--accent); }}
.find-header {{ display:flex; align-items:center; gap:6px; margin-bottom:4px; flex-wrap:wrap; }}
.find-badge {{ padding:1px 6px; border-radius:4px; font-size:10px; font-weight:600; }}
.badge-article {{ background:#1e3a5f; color:#93c5fd; }}
.badge-pin {{ background:#3b0764; color:#d8b4fe; }}
.badge-priority {{ background:#78350f; color:#fde68a; }}
.find-time {{ font-size:10px; color:var(--dim); margin-left:auto; }}
.find-author {{ font-weight:600; font-size:13px; }}
.find-title {{ font-size:12px; color:var(--dim); line-height:1.4; margin-bottom:4px; }}
.find-stocks {{ display:flex; flex-wrap:wrap; gap:3px; }}
.stock-tag {{
  padding:1px 6px; border-radius:4px; font-size:11px; font-weight:500;
}}
.tag-buy {{ background:#14532d; color:#86efac; }}
.tag-sell {{ background:#7f1d1d; color:#fca5a5; }}
.tag-hold {{ background:#1e3a5f; color:#93c5fd; }}
.tag-watch {{ background:#451a03; color:#fdba74; }}
.tag-empty {{ background:#292524; color:#a8a29e; }}
</style>
</head>
<body>
<h1>📊 知乎监控 · 今日发现</h1>
<div id="meta">加载中...</div>
<div id="stats"></div>
<div id="findings-list" class="card-body"></div>

<script>
var FINDINGS_DATA = {data_json};

function render() {{
  var data = FINDINGS_DATA;
  var meta = document.getElementById('meta');
  var stats = document.getElementById('stats');
  var list = document.getElementById('findings-list');

  if (!data || !data.items || data.items.length === 0) {{
    list.innerHTML = '<div style="text-align:center;padding:40px;color:var(--dim)"><div style="font-size:36px;margin-bottom:8px">📭</div><div style="font-size:14px;font-weight:600">' + (data.date || '今日') + '暂无发现</div><div style="font-size:12px">监控运行中，新内容将自动显示</div></div>';
    meta.textContent = '更新于 ' + (data.updated || '-') + ' · 无数据';
    return;
  }}

  meta.textContent = '更新于 ' + data.updated + ' · ' + data.items.length + ' 条发现 · ' + data.stats.stocks + ' 只个股';

  stats.innerHTML = [
    '<span class="stat">👤 ' + data.stats.users + ' 位博主</span>',
    '<span class="stat">📦 ' + data.items.length + ' 条发现</span>',
    '<span class="stat">📈 ' + data.stats.stocks + ' 只个股</span>',
  ].join('');

  var catClass = {{'买入':'tag-buy','卖出':'tag-sell','持仓':'tag-hold','关注':'tag-watch','空仓':'tag-empty'}};
  var catLabel = {{'买入':'📗','卖出':'📕','持仓':'📘','关注':'👀','空仓':'⚪'}};

  list.innerHTML = data.items.map(function(item) {{
    var typeBadge = item.type === 'article'
      ? '<span class="find-badge badge-article">📄 文章</span>'
      : '<span class="find-badge badge-pin">💡 想法</span>';
    var priBadge = item.priority
      ? '<span class="find-badge badge-priority">★ 优先</span>' : '';
    var stocksHtml = item.stocks.length > 0
      ? item.stocks.map(function(s) {{
          return '<span class="stock-tag ' + (catClass[s.cat] || 'tag-watch') + '">'
            + (catLabel[s.cat] || '') + ' ' + escapeHtml(s.name) + '</span>';
        }}).join('')
      : '';

    return '<div class="card-body">'
      + '<div class="find-header">'
      + typeBadge + priBadge
      + '<span class="find-author">' + escapeHtml(item.author) + '</span>'
      + '<span class="find-time">' + (item.time || '') + '</span>'
      + '</div>'
      + '<div class="find-title">' + escapeHtml(item.title) + '</div>'
      + (stocksHtml ? '<div class="find-stocks">' + stocksHtml + '</div>' : '')
      + '</div>';
  }}).join('');
}}

function escapeHtml(s) {{
  if (!s) return '';
  var d = document.createElement('div');
  d.textContent = s;
  return d.innerHTML;
}}

render();
</script>
</body>
</html>"""


def main():
    data = collect_findings()
    if not data or not data["items"]:
        print("NO_DATA")
        return

    os.makedirs(CANVAS_DIR, exist_ok=True)
    html = build_html(data)
    with open(CANVAS_HTML, "w", encoding="utf-8") as f:
        f.write(html)

    print(f"HTML generated: {CANVAS_HTML}")
    print(f"Stats: {data['stats']}")
    print(f"Date: {data['date']}")


if __name__ == "__main__":
    main()
