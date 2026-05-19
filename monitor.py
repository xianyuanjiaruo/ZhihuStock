#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Zhihu stock monitor — API-based, every 30 min.
Tracks specific users' articles & pins, extracts stock names,
detects ONLY new content from TODAY, ignores duplicates.
Stocks are categorized: 买入 / 持仓 / 卖出 / 关注
"""

import json, requests, re, os, sys
from datetime import datetime, timezone, timedelta

# ── Paths ──
BASE = os.path.dirname(os.path.abspath(__file__))
COOKIE_FILE = os.path.join(BASE, "zhihu_cookies.json")
STATE_FILE = os.path.join(BASE, "monitor_state.json")
USERS_FILE = os.path.join(BASE, "users.json")

# ── Stock suffix pattern ──
STOCK_SUFFIX = (
    "股份|科技|智能|能源|材料|医药|生物|工业|信息|电子|电力|数据|"
    "装备|实业|建设|发展|控股|新材|集团|新药|光电|互联|数科|"
    "重工|制造|汽车|证券|银行|保险|航空|航天|传媒|地产|"
    "通信|网络|软件|系统|器件|电路|设备|医疗|机械|化工|"
    "钢铁|黄金|有色|食品|饮料|服装|纺织|环保|水务|燃气|物流|"
    "房产|百货|商贸|旅游|酒店|出版|印刷|包装|化肥|农药|"
    "种业|牧业|渔业|矿业|资源|零部|配体|电梯|电缆|光纤|集成|芯片|"
    "微电|华创|国微|创投|生态|园林|农牧"
)

HEADERS_TEMPLATE = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/134.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.zhihu.com/",
    "x-requested-with": "fetch",
}

BAD_PREFIXES = {
    "关注", "观望", "感谢", "层面", "策略", "早盘", "午后",
    "与", "是", "的", "补涨", "亿", "大唐",
    "期待", "感受", "微信", "虽然", "已经", "可以", "今天",
    "还有", "发布", "分享", "觉得", "知道", "拿到",
    "开启", "看看", "就是", "不是", "其实", "如果",
    "因为", "所以", "而且", "但是", "那么", "正在",
    "还是", "作为", "是我", "所有",
    "享的", "的一", "新入", "入的", "该用", "什么", "没有",
    "你们", "这样", "那个", "这个", "哪些", "为何", "如何",
    "什么", "怎样", "过来", "进去", "上去", "下来", "出来",
    "回到", "进入", "应该", "能够", "可能",
    "格局", "盘讲", "讲的", "和高", "进东",
}

# ── Default category keywords (used when config.json has no keywords section) ──
DEFAULT_KEYWORDS = {
    "买入": ["新入:", "新入", "新开:", "买入:", "加仓:", "低吸:", "追入:", "打板入:", "建仓:", "进场:"],
    "卖出": ["出局:", "止盈:", "止损:", "减仓:", "卖出:", "清仓:", "止盈出局:", "离场:", "抛:"],
    "持仓": ["持有:", "持仓:", "持股:", "继续持有:", "格局"],
    "空仓": ["空仓:"],
    "关注": ["可以看看", "尾盘看看", "尾盘关注", "关注:", "看好:", "留意:", "预选:", "观察:"],
}


def load_keywords():
    """Load trigger keywords from config.json, fall back to defaults."""
    cfg_file = os.path.join(BASE, "config.json")
    try:
        with open(cfg_file, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        kw = cfg.get("keywords", {})
        if kw:
            return kw
    except Exception:
        pass
    return dict(DEFAULT_KEYWORDS)


KEYWORDS = load_keywords()

# Dynamic: build category data from KEYWORDS config
CATEGORIES = {}  # cat_name -> {"triggers": [...], "bare_kw": [...]}
CAT_ORDER = ["买入", "卖出", "持仓", "空仓", "关注"]  # display order/priority
for cat in CAT_ORDER:
    triggers = KEYWORDS.get(cat, DEFAULT_KEYWORDS.get(cat, []))
    bare = [kw.replace(":", "").replace("\uff1a", "") for kw in triggers]
    CATEGORIES[cat] = {"triggers": triggers, "bare_kw": bare}

# Keep individual vars for backward compat
BUY_TRIGGERS   = CATEGORIES["买入"]["triggers"]
SELL_TRIGGERS  = CATEGORIES["卖出"]["triggers"]
HOLD_TRIGGERS  = CATEGORIES["持仓"]["triggers"]
WATCH_TRIGGERS = CATEGORIES["关注"]["triggers"]
# For bare keywords (guess_category)
BOOT_KW   = CATEGORIES["买入"]["bare_kw"]
SELL_KW   = CATEGORIES["卖出"]["bare_kw"]
HOLD_KW   = CATEGORIES["持仓"]["bare_kw"]
WATCH_KW  = CATEGORIES["关注"]["bare_kw"]
# Dynamic trigger map: cat -> bare_kw for context guess
CAT_BARE_KW = {cat: data["bare_kw"] for cat, data in CATEGORIES.items()}
# Dynamic trigger pairs for Phase 1
CAT_TRIGGER_PAIRS = []
for cat in CAT_ORDER:
    if cat in CATEGORIES:
        for t in CATEGORIES[cat]["triggers"]:
            CAT_TRIGGER_PAIRS.append((t, cat))
# LOOK_PATTERNS from 关注 + 空仓 (for non-colon bare keyword matching)
LOOK_PATTERNS = CATEGORIES.get("关注", {}).get("bare_kw", []) \
              + CATEGORIES.get("空仓", {}).get("bare_kw", [])

# ── Full A-share stock name matching ──
try:
    from stock_list import get_stock_names_sorted
    _sl, _name_set = get_stock_names_sorted()
    # Sort by length descending for greedy matching
    _sorted_names = sorted(_sl, key=lambda x: (-len(x[1]), x[1]))
    _has_stock_list = bool(_name_set)
    if _has_stock_list:
        import re as _re  # silence unused warning
except Exception:
    _name_set = set()
    _sorted_names = []
    _has_stock_list = False

name_pat = re.compile(r"([一-龥]{2,4})(" + STOCK_SUFFIX + r")")


def _match_stock_names(text):
    """Extract known A-share stock names from text. Uses full-name DB + regex fallback."""
    if not text:
        return []
    found = set()
    if _has_stock_list:
        remaining = text
        for name, _ in _sorted_names:
            if name in remaining:
                found.add(name)
                remaining = remaining.replace(name, "\x00" * len(name), 1)
    for m in name_pat.finditer(text):
        candidate = m.group()
        # A-share stock names never exceed 4 Chinese characters
        if len(candidate) <= 4 and candidate not in found:
            found.add(candidate)
    return list(found)


def _find_missing_stocks(text, already_found):
    """Find stocks from full list not caught by regex-based classification."""
    if not text or not _has_stock_list:
        return []
    result = []
    remaining = text
    for name, _ in _sorted_names:
        if name in remaining and name not in already_found:
            result.append(name)
            remaining = remaining.replace(name, "\x00" * len(name), 1)
    return result

# ── Helpers ──

def load_users():
    """Load user list from users.json. Returns list of (name, url_token, priority)."""
    if not os.path.exists(USERS_FILE):
        print(f"ERROR: {USERS_FILE} not found", file=sys.stderr)
        return []
    try:
        with open(USERS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        users = []
        for u in data.get("users", []):
            if u.get("active", True):
                name = u.get("name", "").strip()
                token = u.get("url_token", "").strip()
                priority = u.get("priority", False)
                if name and token:
                    users.append((name, token, priority))
        # Sort: priority first, then by name
        users.sort(key=lambda x: (not x[2], x[0]))
        if not users:
            print("WARNING: No active users in users.json")
        return users
    except Exception as e:
        print(f"ERROR loading users.json: {e}", file=sys.stderr)
        return []


def load_cookies():
    if not os.path.exists(COOKIE_FILE):
        return None
    with open(COOKIE_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    parts = []
    for c in data.get("cookies", []):
        if "zhihu.com" in c.get("domain", ""):
            parts.append(f"{c['name']}={c['value']}")
    return "; ".join(parts)


def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"seen": {}, "today": ""}


def save_state(state):
    os.makedirs(BASE, exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def today_str():
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")


def is_today_ts(ts):
    if not ts:
        return False
    t = datetime.fromtimestamp(ts, tz=timezone(timedelta(hours=8)))
    return t.strftime("%Y-%m-%d") == today_str()


# ── Stock extraction with category ──

def classify_stocks(text):
    """
    Extract and classify stocks by category from config.json.
    Supports section-header propagation (出→卖出, 入→买入)
    and strips parenthetical noise for better keyword matching.
    """
    if not text:
        return {}

    text = re.sub(r"<[^>]+>", "", text)

    # ── Phase 0: Pre-process ──
    # (a) Normalize line-start section headers into inline markers
    #     so they survive segment-splitting and propagate category to following stocks.
    text = re.sub(
        r'^\s*[出出][：:]?\s*(?=\n|$)',
        '【卖出】', text, flags=re.MULTILINE
    )
    text = re.sub(
        r'^\s*[入入][：:]?\s*(?=\n|$)',
        '【买入】', text, flags=re.MULTILINE
    )

    # (b) Strip parenthetical annotations for keyword matching,
    #     preserving stock names that appear BEFORE the parenthesis.
    text_clean = re.sub(r'[（(][^）)]*[）)]', ' ', text)

    segments = re.split(r"[，、。；\r\n,\.!\?\n]", text_clean)

    VERB_PRE = {"进", "出", "新", "加", "追", "低", "清", "减", "止", "离", "抛", "建", "入"}

    def clean(n, c):
        # Strip single-char verb prefixes like 进/出
        while c and c[0] in VERB_PRE:
            c, n = c[1:], n[1:]
        while len(c) >= 4 and c[:2] in BAD_PREFIXES:
            c, n = c[2:], n[2:]
        # A-share stock names never exceed 4 Chinese characters; reject regex false positives
        if len(n) > 4:
            return None
        return n if len(c) >= 2 and c[:2] not in BAD_PREFIXES else None

    def guess_category(seg):
        """Return category name for a segment based on bare keyword match."""
        for cat in CAT_ORDER:
            if cat in CAT_BARE_KW:
                for kw in CAT_BARE_KW[cat]:
                    if kw in seg:
                        return cat
        return None

    # Categories that don't extract stock names (state-only)
    NO_EXTRACT_CATS = {"空仓"}

    # Build result dict dynamically from config categories
    result = {cat: [] for cat in CAT_ORDER if cat in CATEGORIES}
    fallback_cat = "关注" if "关注" in result else (list(result.keys())[0] if result else "关注")

    # Track current section propagated from headers like 出/入
    current_section = None

    for seg in segments:
        seg = seg.strip()
        if not seg:
            continue

        # ── Section header marker? ──
        if seg == '【卖出】':
            current_section = '卖出'
            continue
        if seg == '【买入】':
            current_section = '买入'
            continue

        # Phase 0: No-extract categories (e.g. 空仓 → just tag placeholder name)
        is_no_extract = False
        for cat in NO_EXTRACT_CATS:
            if cat in CAT_BARE_KW:
                for kw in CAT_BARE_KW[cat]:
                    if kw in seg:
                        placeholder = "空仓" if cat == "空仓" else cat
                        if placeholder not in result.get(cat, []):
                            result[cat].append(placeholder)
                        is_no_extract = True
                        break
            if is_no_extract:
                break
        if is_no_extract:
            current_section = None
            continue

        # Phase 1: After trigger keywords (highest confidence)
        for trigger, cat in CAT_TRIGGER_PAIRS:
            if cat in NO_EXTRACT_CATS:
                continue
            if trigger in seg:
                idx = seg.find(trigger)
                after = seg[idx + len(trigger):].strip()
                after = re.sub(r"^(?:还是|的|一支|一个|一下|了|继续|坐等|也是|继续|就)", "", after)
                for m in name_pat.finditer(after):
                    cleaned = clean(m.group(), m.group(1))
                    if cleaned and cleaned not in result.get(cat, []):
                        if cat in result:
                            result[cat].append(cleaned)
                            current_section = None

        # Phase 2: LOOK_PATTERNS (bare keyword in text → fallback cat)
        for lp in LOOK_PATTERNS:
            if lp in seg:
                after = seg[seg.find(lp) + len(lp):]
                for m in name_pat.finditer(after):
                    cleaned = clean(m.group(), m.group(1))
                    if cleaned:
                        already = any(cleaned in result[c] for c in result)
                        if not already and fallback_cat in result:
                            result[fallback_cat].append(cleaned)

        # Phase 3: General match with context or current section
        ctx_cat = guess_category(seg)
        cat_to_use = ctx_cat if ctx_cat else (current_section if current_section else None)
        for m in name_pat.finditer(seg):
            cleaned = clean(m.group(), m.group(1))
            if not cleaned:
                continue
            if cat_to_use and cat_to_use in result:
                if cleaned not in result[cat_to_use]:
                    result[cat_to_use].append(cleaned)
            elif not any(cleaned in result[c] for c in result):
                if fallback_cat in result:
                    result[fallback_cat].append(cleaned)

    # Phase 4: Full stock list match — catch stocks missed by regex
    all_classified = set()
    for cat_stocks in result.values():
        all_classified.update(cat_stocks)
    for seg in segments:
        for name in _find_missing_stocks(seg, all_classified):
            if fallback_cat in result and name not in all_classified:
                result[fallback_cat].append(name)
                all_classified.add(name)

    return {k: v for k, v in result.items() if v}


def format_stocks(stocks_dict):
    """Format categorized stocks for display."""
    if not stocks_dict:
        return ""

    labels = {
        "买入": "📗 买入", "卖出": "📕 卖出",
        "持仓": "📘 持仓", "空仓": "⚪ 空仓", "关注": "👀 关注",
    }
    order = [c for c in CAT_ORDER if c in stocks_dict]
    parts = []
    for cat in order:
        names = stocks_dict.get(cat, [])
        if names:
            lbl = labels.get(cat, f"🏷 {cat}")
            parts.append(f"{lbl}: {'、'.join(names)}")
    return " │ ".join(parts)


# ── API calls ──

def get_user_articles(cookies, uid, limit=5):
    url = f"https://www.zhihu.com/api/v4/members/{uid}/articles?limit={limit}"
    headers = dict(HEADERS_TEMPLATE, Cookie=cookies)
    r = requests.get(url, headers=headers, timeout=10)
    if r.status_code != 200:
        return [], r.status_code
    return r.json().get("data", []), 200


def get_user_pins(cookies, uid, limit=5):
    url = f"https://www.zhihu.com/api/v4/members/{uid}/pins?limit={limit}"
    headers = dict(HEADERS_TEMPLATE, Cookie=cookies)
    r = requests.get(url, headers=headers, timeout=10)
    if r.status_code != 200:
        return [], r.status_code
    return r.json().get("data", []), 200


def get_article_detail(cookies, article_id):
    """Fetch full article content from Zhuanlan API (incl. stock picks at end)."""
    url = f"https://zhuanlan.zhihu.com/api/articles/{article_id}"
    headers = dict(HEADERS_TEMPLATE, Cookie=cookies)
    try:
        r = requests.get(url, headers=headers, timeout=10)
        if r.status_code == 200:
            return r.json()
    except Exception:
        pass
    return None


def session_expired(status_code, text=""):
    if status_code in (401, 403):
        if "登录" in str(text[:200]) or "signin" in str(text[:200]):
            return True
        if '"error"' in str(text[:300]):
            return True
    return False


# ── Main ──

def main():
    cookies = load_cookies()
    if not cookies:
        print("NO_COOKIES")
        return

    state = load_state()
    new_findings = []
    need_cookie_refresh = False
    today = today_str()

    if state.get("today") != today:
        state["seen"] = {}
        state["today"] = today
        save_state(state)

    active_users = load_users()
    if not active_users:
        print("NO_USERS")
        return

    for user_name, uid, is_priority in active_users:
        try:
            articles, code_a = get_user_articles(cookies, uid)
            if session_expired(code_a, str(articles)):
                need_cookie_refresh = True
                continue

            pins, _ = get_user_pins(cookies, uid)

            for art in articles:
                title = art.get("title", "")
                excerpt = re.sub(r"<[^>]+>", "", art.get("excerpt", ""))
                created = art.get("created", 0)
                aid = str(art.get("id", ""))

                if not is_today_ts(created):
                    continue

                key = f"{user_name}:article:{aid}"
                if key in state["seen"]:
                    continue

                # Fetch full article content (excerpt is only ~138 chars, misses stock picks)
                full_text = title + " " + excerpt
                detail = get_article_detail(cookies, aid)
                if detail and detail.get("content"):
                    full_text += " " + re.sub(r"<[^>]+>", "", detail.get("content", ""))

                stocks = classify_stocks(full_text)
                if not stocks:
                    continue

                entry = {
                    "type": "article", "title": title,
                    "stocks": stocks, "created": created,
                    "excerpt": excerpt[:200], "priority": is_priority,
                }
                state["seen"][key] = entry
                new_findings.append((user_name, entry))

            for pin in pins:
                cl = pin.get("content", [])
                if isinstance(cl, list):
                    text = " ".join(c.get("content", "") for c in cl if isinstance(c, dict))
                else:
                    text = str(cl)
                text = re.sub(r"<[^>]+>", "", text)
                created = pin.get("created", 0)
                pid = str(pin.get("id", ""))

                if not is_today_ts(created):
                    continue

                key = f"{user_name}:pin:{pid}"
                if key in state["seen"]:
                    continue

                stocks = classify_stocks(text)
                if not stocks:
                    continue

                entry = {
                    "type": "pin", "title": text[:80],
                    "stocks": stocks, "created": created,
                    "excerpt": text[:200], "priority": is_priority,
                }
                state["seen"][key] = entry
                new_findings.append((user_name, entry))

        except Exception as e:
            print(f"[Error] {user_name}: {e}", file=sys.stderr)

    save_state(state)

    if need_cookie_refresh:
        print("SESSION_EXPIRED")
        return

    if not new_findings:
        print("NO_NEW")
        return

    for user_name, post in new_findings:
        kind = "📄 文章" if post["type"] == "article" else "💡 想法"
        date_str = datetime.fromtimestamp(
            post["created"], tz=timezone(timedelta(hours=8))
        ).strftime("%H:%M")
        stocks_line = format_stocks(post["stocks"])
        badge = "★ " if post.get("priority") else ""
        print(f"[{badge}{user_name}] {kind} [{date_str}]")
        print(f"  {post['title']}")
        print(f"  {stocks_line}")
        print()

    print(f"--- {len(new_findings)} 条新发现 ---")


if __name__ == "__main__":
    main()
