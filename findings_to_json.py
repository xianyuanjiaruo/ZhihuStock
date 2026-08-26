#!/usr/bin/env python3
"""Convert zhihuStock findings to JSON for Control UI canvas."""
import json, re, os, sys
from datetime import datetime, timezone, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
CANVAS_DIR = r"H:\openclaw\data\canvas\zhihu-findings"

def parse_findings(text):
    """Parse the monitor output into structured JSON."""
    items = []
    lines = text.strip().split('\n')
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        m = re.match(
            r'^\[(★\s*)?(.+?)\]\s*(📄\s*文章|💡\s*想法)\s*\[(\d{2}:\d{2})\]\s*$',
            line
        )
        if m:
            priority = bool(m.group(1))
            author = m.group(2).strip()
            content_type = 'article' if '文章' in m.group(3) else 'pin'
            time_str = m.group(4)
            i += 1
            title = lines[i].strip() if i < len(lines) else ''
            i += 1
            stocks_line = lines[i].strip() if i < len(lines) else ''
            i += 1
            stocks = []
            if stocks_line:
                cat_map = {
                    '📗': '买入', '📕': '卖出',
                    '📘': '持仓', '👀': '关注', '⚪': '空仓'
                }
                for part in stocks_line.split('│'):
                    part = part.strip()
                    for emoji, cat in cat_map.items():
                        if part.startswith(emoji):
                            names = part[len(emoji):].strip()
                            for prefix in ['买入', '卖出', '持仓', '关注', '空仓']:
                                if names.startswith(prefix):
                                    names = names[len(prefix):].strip().lstrip(':： ')
                                    break
                            for n in re.split(r'[、,，\s]+', names):
                                n = n.strip()
                                if n and n != '空仓':
                                    stocks.append({'name': n, 'cat': cat})
                            break
            items.append({
                'author': author, 'type': content_type,
                'priority': priority, 'time': time_str,
                'title': title, 'stocks': stocks
            })
        i += 1
    return items


def main():
    pending_file = os.path.join(BASE, 'pending', 'pending_notify.txt')
    if not os.path.exists(pending_file):
        print("NO_PENDING_FILE")
        return

    with open(pending_file, 'r', encoding='utf-8') as f:
        text = f.read()
    if not text.strip():
        print("EMPTY_PENDING")
        return

    items = parse_findings(text)
    now = datetime.now(timezone(timedelta(hours=8)))
    unique_stocks = set()
    for item in items:
        for s in item['stocks']:
            unique_stocks.add(s['name'])

    data = {
        'updated': now.strftime('%Y-%m-%d %H:%M:%S'),
        'date': now.strftime('%Y-%m-%d'),
        'items': items,
        'stats': {
            'total': len(items),
            'users': len(set(i['author'] for i in items)),
            'stocks': len(unique_stocks),
        }
    }

    os.makedirs(CANVAS_DIR, exist_ok=True)
    json_path = os.path.join(CANVAS_DIR, 'findings.json')
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"OK: {len(items)} items -> {json_path}")
    print(f"Stats: {data['stats']}")


if __name__ == '__main__':
    main()
