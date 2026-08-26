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

# ── Inactivity auto-removal ──
INACTIVE_DAYS = 30  # consecutive days without any content → auto-deactivate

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
    # ── Stock-suffix false positives (industry/description terms matched by regex) ──
    "底部", "主营", "消费", "高位", "能源", "机会",
    "关键", "最近", "走的", "资源", "相关", "单车",
    "又是", "亿元", "主投", "底部",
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
    # Tuple is (code, name) from stock_list - swap to (name, code)
    _sorted_names = sorted([(n, c) for c, n in _sl], key=lambda x: (-len(x[0]), x[0]))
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
        # Only accept suffix regex matches that are in the real stock list
        if len(candidate) <= 4 and candidate not in found and _is_real_stock(candidate):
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


def _is_real_stock(name):
    """Validate a candidate stock name against the real A-share stock list.
    Returns True if it's a known stock, or if no stock list is available (allow through).
    """
    if not name:
        return False
    if not _has_stock_list:
        return True  # no reference list, let it through
    return name in _name_set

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
            state = json.load(f)
        if "last_active" not in state:
            state["last_active"] = {}
        if "last_cleanup_check" not in state:
            state["last_cleanup_check"] = ""
        return state
    return {"seen": {}, "today": "", "last_active": {}, "last_cleanup_check": ""}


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
    Supports section-header propagation and cross-segment trigger association.
    """
    if not text:
        return {}

    text = re.sub(r"<[^>]+>", "", text)

    # ── Phase 0: Pre-process ──
    text = re.sub(
        r'^\s*[出出][：:]?\s*(?=\n|$)',
        '【卖出】', text, flags=re.MULTILINE
    )
    text = re.sub(
        r'^\s*[入入][：:]?\s*(?=\n|$)',
        '【买入】', text, flags=re.MULTILINE
    )
    text_clean = re.sub(r"[（(][^）)]*[）)]", " ", text)
    # Normalize full-width colon to half-width for consistent trigger matching
    text_clean = text_clean.replace("：", ":")

    segments = re.split(r"[，、。；\r\n,\.!\?\n]", text_clean)

    VERB_PRE = {"进", "出", "新", "加", "追", "低", "清", "减", "止", "离", "抛", "建", "入"}

    def clean(n, c):
        while c and c[0] in VERB_PRE:
            c, n = c[1:], n[1:]
        while len(c) >= 4 and c[:2] in BAD_PREFIXES:
            c, n = c[2:], n[2:]
        if len(n) > 4:
            return None
        return n if len(c) >= 2 and c[:2] not in BAD_PREFIXES else None

    def guess_category(seg):
        for cat in CAT_ORDER:
            if cat in CAT_BARE_KW:
                for kw in CAT_BARE_KW[cat]:
                    if kw in seg:
                        return cat
        return None

    NO_EXTRACT_CATS = {"空仓"}
    result = {cat: [] for cat in CAT_ORDER if cat in CATEGORIES}
    fallback_cat = "关注" if "关注" in result else (list(result.keys())[0] if result else "关注")

    current_section = None

    # ── Phase 0.5: Sentence-level pre-scan ──
    # Uses sentence boundaries, not commas, so trigger words connect with all
    # stock names in the same sentence. Handles "持有：雷赛智能，北方华创".
    sent_boundary = re.compile(r'[。！？；\n;]+')
    for sentence in sent_boundary.split(text_clean):
        sentence = sentence.strip()
        if not sentence:
            continue
        sent_cat = None
        for trigger, cat in CAT_TRIGGER_PAIRS:
            if cat in NO_EXTRACT_CATS:
                continue
            if trigger in sentence:
                sent_cat = cat
                break
        if sent_cat is None:
            continue
        for name in _find_missing_stocks(sentence, set()):
            if name not in result.get(sent_cat, []):
                if sent_cat in result:
                    result[sent_cat].append(name)
        for m in name_pat.finditer(sentence):
            cleaned = clean(m.group(), m.group(1))
            if cleaned and cleaned not in result.get(sent_cat, []) and _is_real_stock(cleaned):
                if sent_cat in result:
                    result[sent_cat].append(cleaned)

    for seg in segments:
        seg = seg.strip()
        if not seg:
            continue

        if seg == '【卖出】':
            current_section = '卖出'
            continue
        if seg == '【买入】':
            current_section = '买入'
            continue

        # Phase 0: No-extract categories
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

        # Phase 1: Trigger keyword -> scan entire segment for stocks
        for trigger, cat in CAT_TRIGGER_PAIRS:
            if cat in NO_EXTRACT_CATS:
                continue
            if trigger in seg:
                for m in name_pat.finditer(seg):
                    cleaned = clean(m.group(), m.group(1))
                    if cleaned and _is_real_stock(cleaned):
                        for c in list(result.keys()):
                            if c != cat and cleaned in result.get(c, []):
                                result[c].remove(cleaned)
                        if cleaned not in result.get(cat, []):
                            if cat in result:
                                result[cat].append(cleaned)
                                current_section = None

        # Phase 2: LOOK_PATTERNS
        for lp in LOOK_PATTERNS:
            if lp in seg:
                after = seg[seg.find(lp) + len(lp):]
                for m in name_pat.finditer(after):
                    cleaned = clean(m.group(), m.group(1))
                    if cleaned and _is_real_stock(cleaned):
                        already = any(cleaned in result[c] for c in result)
                        if not already and fallback_cat in result:
                            result[fallback_cat].append(cleaned)

        # Phase 3: General match with dedup
        ctx_cat = guess_category(seg)
        cat_to_use = ctx_cat if ctx_cat else (current_section if current_section else None)
        for m in name_pat.finditer(seg):
            cleaned = clean(m.group(), m.group(1))
            if not cleaned or not _is_real_stock(cleaned):
                continue
            if cat_to_use and cat_to_use in result:
                for c in list(result.keys()):
                    if c != cat_to_use and cleaned in result.get(c, []):
                        result[c].remove(cleaned)
                if cleaned not in result[cat_to_use]:
                    result[cat_to_use].append(cleaned)
            elif not any(cleaned in result[c] for c in result):
                if fallback_cat in result:
                    result[fallback_cat].append(cleaned)

    # Phase 4: Full stock list match
    all_classified = set()
    for cat_stocks in result.values():
        all_classified.update(cat_stocks)
    for seg in segments:
        for name in _find_missing_stocks(seg, all_classified):
            if fallback_cat in result and name not in all_classified:
                result[fallback_cat].append(name)
                all_classified.add(name)

    # Phase 4b: Reclassify fallback stocks by sentence-level trigger
    if fallback_cat in result and result.get(fallback_cat):
        sent_boundary = re.compile(r"[\u3002\uff01\uff1f\uff1b\n;]+")
        for stock in list(result[fallback_cat]):
            for sent in sent_boundary.split(text):
                if stock in sent:
                    sent_cat = None
                    for trigger, cat in CAT_TRIGGER_PAIRS:
                        if cat in NO_EXTRACT_CATS:
                            continue
                        if trigger in sent:
                            sent_cat = cat
                            break
                    if sent_cat and sent_cat in result:
                        result[sent_cat].append(stock)
                        result[fallback_cat].remove(stock)
                    break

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

def get_user_articles(cookies, uid, limit=20):
    url = f"https://www.zhihu.com/api/v4/members/{uid}/articles?limit={limit}"
    headers = dict(HEADERS_TEMPLATE, Cookie=cookies)
    r = requests.get(url, headers=headers, timeout=10)
    if r.status_code != 200:
        return [], r.status_code
    return r.json().get("data", []), 200


def get_user_pins(cookies, uid, limit=20):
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

def format_cached_summary(state):
    """Show a summary of today's cached content instead of just NO_NEW."""
    seen = state.get("seen", {})
    today = state.get("today", "")
    if not seen or not today:
        return None

    now = datetime.now(timezone(timedelta(hours=8)))
    today_local = now.strftime("%Y-%m-%d")
    if today != today_local:
        return None

    total_items = len(seen)
    articles = sum(1 for k in seen if ":article:" in k)
    pins = sum(1 for k in seen if ":pin:" in k)
    with_stocks = sum(1 for e in seen.values() if e.get("has_stocks"))
    unique_users = len(set(k.split(":", 1)[0] for k in seen))

    # Count unique stocks
    all_stocks = set()
    for entry in seen.values():
        for cat, names in entry.get("stocks", {}).items():
            if isinstance(names, list):
                all_stocks.update(n for n in names if n != "空仓")

    lines = [
        f"📊 今日扫描摘要 ({today})",
        f"  博主: {unique_users} 位 | 内容: {total_items} 条 ({articles} 文章 + {pins} 想法)",
        f"  含股票: {with_stocks} 条 | 提取个股: {len(all_stocks)} 只",
        f"  (运行 --force 可重新扫描所有内容)",
    ]
    return "\n".join(lines) + "\n"


def main():
    # ── Handle --force: re-scan all today's content ──
    force_rescan = "--force" in sys.argv
    if force_rescan:
        sys.argv = [a for a in sys.argv if a != "--force"]

    cookies = load_cookies()
    if not cookies:
        print("NO_COOKIES")
        return

    state = load_state()
    new_findings = []
    need_cookie_refresh = False
    today = today_str()

    if state.get("today") != today or force_rescan:
        state["seen"] = {}
        state["today"] = today
        save_state(state)
        if force_rescan:
            print(f"[Info] 强制重新扫描 {today} 的所有内容\n")
        # 新的一天，清理昨日残留的推送文件
        pending_file = os.path.join(BASE, "pending", "pending_notify.txt")
        try:
            if os.path.exists(pending_file):
                open(pending_file, "w", encoding="utf-8").close()
        except Exception:
            pass

    active_users = load_users()
    if not active_users:
        print("NO_USERS")
        return

    api_fail_count = 0
    api_ok_count = 0
    all_seen_count = 0

    for user_name, uid, is_priority in active_users:
        user_ok = True
        try:
            articles, code_a = get_user_articles(cookies, uid)
            if session_expired(code_a, str(articles)):
                need_cookie_refresh = True
                api_fail_count += 1
                continue

            pins, code_p = get_user_pins(cookies, uid)

            if code_a != 200 or code_p != 200:
                user_ok = False

            # ── Track last active date for inactivity cleanup ──
            if code_a == 200:
                has_today = any(is_today_ts(a.get("created", 0)) for a in articles) or \
                            any(is_today_ts(p.get("created", 0)) for p in pins)
                if has_today:
                    state["last_active"][uid] = today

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
                has_stocks = bool(stocks)
                all_seen_count += 1

                entry = {
                    "type": "article", "title": title,
                    "stocks": stocks if has_stocks else {},
                    "created": created,
                    "excerpt": excerpt[:200], "priority": is_priority,
                    "has_stocks": has_stocks,
                }
                state["seen"][key] = entry
                if has_stocks:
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
                has_stocks = bool(stocks)
                all_seen_count += 1

                entry = {
                    "type": "pin", "title": text[:80],
                    "stocks": stocks if has_stocks else {},
                    "created": created,
                    "excerpt": text[:200], "priority": is_priority,
                    "has_stocks": has_stocks,
                }
                state["seen"][key] = entry
                if has_stocks:
                    new_findings.append((user_name, entry))

        except Exception as e:
            print(f"[Error] {user_name}: {e}", file=sys.stderr)
            user_ok = False

        if user_ok:
            api_ok_count += 1
        else:
            api_fail_count += 1

    # ── Run cleanup for inactive users (once per day) ──
    deactivated = []
    if state.get("last_cleanup_check", "") != today:
        deactivated = _cleanup_inactive_users(state, active_users)
        state["last_cleanup_check"] = today

    save_state(state)

    if need_cookie_refresh:
        print("SESSION_EXPIRED")
        return

    if not new_findings and not deactivated:
        summary = format_cached_summary(state)
        if summary:
            # Summary goes to stderr (visible in interactive runs, ignored by cron pipeline)
            print(summary, file=sys.stderr)
            print("NO_NEW")
        else:
            print("NO_NEW")
        return

    # 按时间倒序输出（最新在前）
    new_findings.sort(key=lambda x: x[1]["created"], reverse=True)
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

    if deactivated:
        print("📋 博主状态更新")
        print("---")
        for name, uid, last in deactivated:
            print(f"  🔴 {name} → 已自动停用（{INACTIVE_DAYS}天无更新，上次活跃 {last}）")
        print()

    parts = []
    if new_findings:
        parts.append(f"{len(new_findings)} 条新发现")
    if all_seen_count > 0:
        parts.append(f"{all_seen_count} 条总处理")
    if deactivated:
        parts.append(f"{len(deactivated)} 位博主停用")
    if api_fail_count > 0:
        parts.append(f"{api_fail_count} 位请求失败")
    print(f"--- {' · '.join(parts)} ---")


def _cleanup_inactive_users(state, active_users):
    """
    Check for users inactive for INACTIVE_DAYS consecutive days.
    Deactivates them in users.json (active: false), preserves entry for recovery.
    Returns list of (name, url_token, last_active_date) for deactivated users.
    """
    last_active = state.get("last_active", {})
    today = today_str()
    now_date = datetime.now(timezone(timedelta(hours=8))).date()

    deactivated = []
    for user_name, uid, _ in active_users:
        last = last_active.get(uid, "")
        if not last:
            continue  # no tracking data yet (newly added user)
        try:
            last_date = datetime.strptime(last, "%Y-%m-%d").date()
        except (ValueError, TypeError):
            continue
        days_inactive = (now_date - last_date).days
        if days_inactive >= INACTIVE_DAYS:
            deactivated.append((user_name, uid, last))

    if not deactivated:
        return []

    # Mark users as inactive in users.json
    try:
        with open(USERS_FILE, "r", encoding="utf-8") as f:
            user_data = json.load(f)

        for name, uid, last in deactivated:
            for u in user_data.get("users", []):
                if u.get("url_token") == uid and u.get("active", True):
                    u["active"] = False
                    note = u.get("note", "")
                    removal_note = f"自动停用（{today}，{INACTIVE_DAYS}天无更新）"
                    u["note"] = f"{note}; {removal_note}" if note else removal_note
                    break

        with open(USERS_FILE, "w", encoding="utf-8") as f:
            json.dump(user_data, f, ensure_ascii=False, indent=2)

        print(f"[Cleanup] 已停用 {len(deactivated)} 位博主：{', '.join(n for n,_,_ in deactivated)}",
              file=sys.stderr)

    except Exception as e:
        print(f"[Cleanup Error] 停用写入失败: {e}", file=sys.stderr)

    return deactivated


if __name__ == "__main__":
    main()
