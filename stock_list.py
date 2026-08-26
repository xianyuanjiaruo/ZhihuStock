"""
stock_list.py — A-share stock name list via Sina Finance API.
Cache saved to stock_list.json for fast reloading.

Usage:
    from stock_list import get_stock_names_sorted
    sorted_list, name_set = get_stock_names_sorted()
    # sorted_list: [(name, code), ...] sorted by name length desc
    # name_set: set of all stock names for quick check
"""

import os, json, sys, re, requests, time
from datetime import datetime, timezone, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
CACHE_FILE = os.path.join(BASE, "stock_list.json")
TIMEOUT = 30
SINA_URL = "http://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData?page={page}&num=100&sort=code&asc=1&node=hs_a"

STOCK_SUFFIX = (
    "股份|科技|智能|能源|材料|医药|生物|工业|信息|电子|电力|数据|"
    "装备|实业|建设|发展|控股|新材|集团|新药|光电|互联|数科|"
    "重工|制造|汽车|证券|银行|保险|航空|航天|传媒|地产|"
    "通信|网络|软件|系统|器件|电路|设备|医疗|机械|化工|"
    "钢铁|黄金|有色|食品|饮料|服装|纺织|环保|水务|燃气|物流|"
    "房产|百货|商贸|旅游|酒店|出版|印刷|包装|化肥|农药|"
    "种业|牧业|渔业|矿业|资源|零部|配体|电梯|电缆|光纤|集成|芯片|"
    "微电|华创|国微|创投"
)
RE_SUFFIX = re.compile(r"([\u4e00-\u9fa5]{2,4})(" + STOCK_SUFFIX + r")")


def fetch_from_sina():
    """Fetch all A-share stock names from Sina Finance API (paginated)."""
    all_stocks = []
    page = 1
    while True:
        try:
            url = SINA_URL.format(page=page)
            r = requests.get(url, timeout=TIMEOUT)
            r.raise_for_status()
            data = r.json()
            if not data or len(data) == 0:
                break
            for item in data:
                code = str(item.get("code", "")).strip()
                name = str(item.get("name", "")).strip()
                # Clean stock names: preserve *ST prefix (avoids false positives for common words)
                # Only normalize whitespace
                name = name.replace("\u00a0", "").replace(" ", "").strip()
                if code and name:
                    all_stocks.append((code, name))
            if len(data) < 50:
                break
            page += 1
            time.sleep(0.3)
        except Exception as e:
            print(f"[stock_list] page {page} error: {e}", file=sys.stderr)
            break
    return all_stocks


def fetch_stock_list():
    """Try Sina first, then East Money as fallback."""
    stocks = fetch_from_sina()
    if stocks:
        return stocks
    return []


def save_cache(stocks):
    os.makedirs(BASE, exist_ok=True)
    data = {
        "updated": datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M"),
        "count": len(stocks),
        "stocks": [{"code": c, "name": n} for c, n in stocks],
    }
    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_cache():
    if not os.path.exists(CACHE_FILE):
        return None
    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return [(s["code"], s["name"]) for s in data.get("stocks", [])]
    except Exception:
        return None


def ensure_stock_list():
    """Load from cache or fetch. Returns list of (code, name)."""
    cached = load_cache()
    if cached:
        return cached
    stocks = fetch_stock_list()
    if stocks:
        save_cache(stocks)
    return stocks


def get_stock_names_sorted():
    """
    Get stock names sorted by length descending for greedy matching.
    Returns (sorted_list, name_set).
    sorted_list: [(name, code), ...] with longest names first.
    name_set: set of all names for O(1) lookup.
    """
    stocks = ensure_stock_list()
    if not stocks:
        return [], set()
    sorted_list = sorted(stocks, key=lambda x: (-len(x[1]), x[1]))
    name_set = set(n for _, n in stocks)
    return sorted_list, name_set


def extract_stock_names(text):
    """
    Extract known stock names from text.
    Uses full-name matching first, falls back to suffix regex.
    Returns list of matched stock names.
    """
    if not text:
        return []

    found = set()
    sorted_list, name_set = get_stock_names_sorted()

    if name_set:
        # Try matching known stock names (longer names first)
        remaining = text
        for code, name in sorted_list:  # sorted_list is [(code, name), ...]
            if name in remaining:
                found.add(name)
                # Remove this match from remaining to avoid overlapping matches
                remaining = remaining.replace(name, "\x00" * len(name), 1)

    # Fallback: suffix regex — only accept if the name is in the real stock list
    if name_set:
        for m in RE_SUFFIX.finditer(text):
            name = m.group()
            if len(name) <= 6 and name in name_set:
                found.add(name)

    return list(found)


if __name__ == "__main__":
    stocks = ensure_stock_list()
    print(f"Loaded {len(stocks)} stocks")
    if stocks:
        print(f"First 5: {stocks[:5]}")
        test_text = "进烽火通信，出长电科技，格局东材科技，通富微电，北方华创"
        matches = extract_stock_names(test_text)
        print(f"Match test: {matches}")
