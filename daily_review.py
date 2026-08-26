import json, os, sys, time, re
from datetime import datetime, timezone, timedelta
from collections import defaultdict

BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASE, "config.json")
PENDING_DIR = os.path.join(BASE, "pending")
PENDING_FILE = os.path.join(PENDING_DIR, "pending_daily_review.txt")
LOG_DIR = os.path.join(BASE, "wecomlog")

CST = timezone(timedelta(hours=8))


# ═══════════════════════════════════════════
# 行业分类器（基于股票名称关键词）
# ═══════════════════════════════════════════

# 关键词优先级：靠前的先匹配，匹配后不再继续
SECTOR_KEYWORDS = [
    # (sector_name, [keyword_list])
    ('银行', ['银行', '商行', '农商']),
    ('证券', ['证券', '券商']),
    ('保险', ['保险', '人寿', '人保']),
    ('半导体/芯片', ['半导体', '芯片', '集成电路', '晶圆', '封测', '微电', '华创', '国微', '中微', '硅业', '硅片', '光刻']),
    ('新能源/汽车', ['新能源车', '新能源汽车', '电池', '锂电', '比亚迪', '宁德', '特斯拉', '汽车', '汽配', '整车']),
    ('光伏/风电', ['光伏', '风能', '太阳能', '隆基', '通威', '阳光电源', '逆变器', '光伏设备']),
    ('生物医药', ['医药', '药业', '医疗', '生物', '制药', '药', '医', '健康', '康']),
    ('人工智能/大模型', ['人工智能', '大模型', 'AI', '智能', '机器人', '机器', '科大讯飞', '海康']),
    ('消费电子/面板', ['消费电子', '面板', 'LED', '元器件', '电子', '光电', '光电子', '显示']),
    ('军工/航天', ['军工', '航天', '航空', '国防', '船舶', '中航', '航发', '中国卫星']),
    ('云计算/算力', ['云计算', '算力', '服务器', '数据中心', 'IDC', '光模块', '光通信', 'CPO']),
    ('有色/黄金/钢铁', ['有色', '黄金', '钢铁', '铜', '铝', '锌', '矿业', '金属', '稀土', '钨', '钼']),
    ('化工/化纤', ['化工', '化学', '化纤', '化肥', '农药', '塑料', '橡胶', '树脂', '涂料', '新材料']),
    ('大消费/食品', ['白酒', '酒', '食品', '饮料', '乳业', '调味', '消费', '零售', '百货', '连锁']),
    ('地产/基建', ['地产', '房产', '置业', '建筑', '建设', '基建', '工程', '路桥', '城投']),
    ('电力/能源', ['电力', '能源', '燃气', '核电', '水电', '火电', '电网']),
    ('环保/水务', ['环保', '水务', '环境', '节能', '碳中和']),
    ('通信/5G', ['通信', '通讯', '5G', '光纤', '移动', '联通', '电信']),
    ('软件/互联网', ['软件', '互联网', '数据', '信息', '数字', '网络', '科技', '数科']),
    ('传媒/游戏', ['传媒', '影视', '游戏', '广告', '广电', '出版', '文化']),
    ('家电/轻工', ['家电', '电器', '家具', '家居', '家纺', '纺织', '服装', '服饰', '鞋']),
    ('机械/自动化', ['机械', '装备', '设备', '精密', '自动化', '机床', '电梯', '重工']),
    ('物流/运输', ['物流', '运输', '快递', '航运', '航空', '海运', '公交', '高速']),
    ('农业/养殖', ['农业', '农', '种业', '牧业', '渔业', '养殖', '饲料', '温氏', '牧原']),
    ('建材/水泥', ['建材', '水泥', '玻璃', '陶瓷', '管材', '防水']),
    ('教育/培训', ['教育', '培训', '在线教育']),
    ('其他', []),  # catch-all
]

# Build quick-lookup: for each stock name, find its sector
# Use the first matching keyword (longest match first)
SECTOR_LOOKUP_CACHE = None


def _build_sector_cache(stock_names):
    """Build sector cache: for each stock name, determine sector."""
    cache = {}
    # Build keyword -> sector mapping (sorted by keyword length descending for greedy matching)
    kw_to_sector = []
    for sector, keywords in SECTOR_KEYWORDS:
        for kw in keywords:
            if kw:
                kw_to_sector.append((kw, sector))
    kw_to_sector.sort(key=lambda x: -len(x[0]))

    for name in stock_names:
        if not name:
            cache[name] = '其他'
            continue
        matched = False
        for kw, sector in kw_to_sector:
            if kw in name:
                cache[name] = sector
                matched = True
                break
        if not matched:
            cache[name] = '其他'
    return cache


def classify_stock_sector(name, name_to_sector_cache=None):
    """Classify a stock into a sector based on its name."""
    if name_to_sector_cache and name in name_to_sector_cache:
        return name_to_sector_cache[name]
    # Fallback: direct lookup
    for sector, keywords in SECTOR_KEYWORDS:
        if sector == '其他':
            continue
        for kw in keywords:
            if kw and kw in name:
                return sector
    return '其他'


# ═══════════════════════════════════════════
# HTTP 工具
# ═══════════════════════════════════════════

def _get(url, params=None, retries=2, source='sina'):
    headers = {
        'sina': {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
                 'Referer': 'https://vip.stock.finance.sina.com.cn/'},
        'tencent': {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
                    'Referer': 'https://stock.qq.com'},
    }.get(source, {})
    for _ in range(retries):
        try:
            r = requests.get(url, params=params, headers=headers, timeout=15)
            r.raise_for_status()
            ct = r.headers.get('Content-Type', '')
            if 'json' in ct:
                return r.json()
            return r.text
        except Exception:
            time.sleep(0.5)
    return None


# ═══════════════════════════════════════════
# 1. 主要指数（腾讯行情 API）
# ═══════════════════════════════════════════

def fetch_indices():
    text = _get('https://qt.gtimg.cn/q=sh000001,sz399001,sz399006,sh000688,sh000300', source='tencent')
    if not text:
        return []
    results = []
    for line in text.strip().split(';'):
        line = line.strip()
        if not line or '="' not in line:
            continue
        try:
            parts = line.split('~')
            if len(parts) < 35:
                continue
            name, code = parts[1], parts[2]
            price = float(parts[3])
            prev_close = float(parts[4])
            change_amt = float(parts[31]) if parts[31] else 0.0
            change_pct = float(parts[32]) if parts[32] else 0.0
            high = float(parts[33]) if parts[33] else 0.0
            low = float(parts[34]) if parts[34] else 0.0
            if change_pct == 0.0 and prev_close > 0:
                change_pct = round((price - prev_close) / prev_close * 100, 2)
            results.append(dict(
                name=name, code=code, price=price,
                change_pct=change_pct, change_amt=change_amt,
                high=high, low=low, prev_close=prev_close,
            ))
        except (ValueError, IndexError):
            continue
    return results


# ═══════════════════════════════════════════
# 2. 全市场数据（新浪分页）
# ═══════════════════════════════════════════

# ═══════════════════════════════════════════
# 2a. 东方财富人气榜
# ═══════════════════════════════════════════

def _fetch_em_hot_rank(top_n=100):
    """
    直接从东方财富人气榜 API 获取真实人气排名。
    基于用户搜索量、页面点击量、交易次数等综合指标。
    返回 [(股票代码, 完整代码), ...] 按排名排序。
    """
    try:
        url = 'https://emappdata.eastmoney.com/stockrank/getAllCurrentList'
        payload = {
            'appId': 'appId01',
            'globalId': '786e4c21-70dc-435a-93bb-38',
            'marketType': '',
            'pageNo': 1,
            'pageSize': top_n,
        }
        headers = {'User-Agent': 'Mozilla/5.0'}
        r = requests.post(url, json=payload, headers=headers, timeout=15)
        data = r.json()
        if data.get('status') == 0 and 'data' in data and data['data']:
            result = []
            for item in data['data']:
                sc = item['sc']  # e.g. 'SH600584' or 'SZ000725'
                # Convert to simple code (remove market prefix)
                code = sc[2:] if len(sc) > 2 else sc
                rc = item.get('rc', 0)  # rank change (positive = rising, negative = falling)
                his_rc = item.get('hisRc', 0)  # recent historical rank change
                result.append((code, sc, rc, his_rc))
            return result
    except Exception as e:
        print(f'    [warn] EM hot rank API failed: {e}', file=sys.stderr)
    return []


# ═══════════════════════════════════════════
# 2b. 同花顺热门行业板块
# ═══════════════════════════════════════════

def _fetch_ths_industry_sectors(top_n=15):
    """
    通过 AKShare 获取同花顺行业板块行情排名。
    数据来源：同花顺数据中心
    包含：涨跌幅、总成交额、主力净流入、上涨/下跌家数、领涨股
    """
    try:
        import akshare as ak
        df = ak.stock_board_industry_summary_ths()
        if df is None or df.empty:
            return []
        result = []
        for _, row in df.iterrows():
            try:
                name = str(row.iloc[1]).strip()
                if not name or name in ('--', ''):
                    continue
                chg = float(row.iloc[2]) if len(row) > 2 else 0.0
                total_amt = float(row.iloc[4]) if len(row) > 4 else 0.0
                net_inflow = float(row.iloc[5]) if len(row) > 5 else 0.0
                up_cnt = int(row.iloc[6]) if len(row) > 6 else 0
                down_cnt = int(row.iloc[7]) if len(row) > 7 else 0
                leader = str(row.iloc[9]) if len(row) > 9 else ''
                leader_chg = float(row.iloc[11]) if len(row) > 11 else 0.0
                result.append(dict(
                    name=name,
                    change_pct=chg,
                    total_amt=total_amt * 1e8,
                    net_inflow=net_inflow * 1e8,
                    up_count=up_cnt,
                    down_count=down_cnt,
                    leader_name=leader,
                    leader_pct=leader_chg,
                    stock_count=up_cnt + down_cnt,
                    limit_up=0,  # filled by merge_zt_pool
                ))
            except (ValueError, TypeError, IndexError):
                continue
        # Limit-up count filled in fetch_market_data
        result.sort(key=lambda x: -x['total_amt'])
        return result[:top_n]
    except ImportError:
        print('    [warn] akshare not installed, skip THS sectors', file=sys.stderr)
    except Exception as e:
        print(f'    [warn] THS industry API failed: {e}', file=sys.stderr)
    return []


def classify_board(code):
    if not code:
        return '其他', 10
    if code.startswith(('300', '301')):
        return '创业板', 20
    elif code.startswith(('688', '689')):
        return '科创板', 20
    elif code.startswith(('8', '4', '920')):
        return '北交所', 30
    elif code.startswith(('600', '601', '603', '605', '000', '001', '002')):
        return '主板', 10
    else:
        return '其他', 10


def fetch_market_data(max_pages=53):
    """
    分页获取全市场 A 股数据（新浪 API，按代码排序）。
    新浪字段:
      changepercent → 涨跌幅(%)
      turnoverratio → 换手率(%)
      amount        → 成交额(元)
      pricechange   → 涨跌额
      trade         → 现价
      settlement    → 昨收
      volume        → 成交量(手)
    """
    all_stocks = []
    page = 1
    page_size = 100

    while page <= max_pages:
        url = (f'http://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/'
               f'Market_Center.getHQNodeData?page={page}&num={page_size}'
               f'&sort=code&asc=0&node=hs_a')
        data = _get(url, source='sina')
        if not data or not isinstance(data, list) or len(data) == 0:
            break
        all_stocks.extend(data)
        if len(data) < page_size:
            break
        page += 1
        time.sleep(0.08)

    if not all_stocks:
        return {}

    # ── Build sector cache from all stock names ──
    stock_names = [str(s.get('name', '')) for s in all_stocks]
    global SECTOR_LOOKUP_CACHE
    if SECTOR_LOOKUP_CACHE is None:
        SECTOR_LOOKUP_CACHE = _build_sector_cache(stock_names)

    # ── Stats ──
    up = down = flat = 0
    limit_up = limit_down = 0
    limit_up_stocks = []
    limit_down_stocks = []
    total_amt = 0.0
    surge = []
    plunge = []

    # Sector-level aggregation
    sector_data = defaultdict(lambda: {
        'total_amt': 0.0, 'stocks': 0, 'up_stocks': 0, 'limit_up': 0,
        'total_chg': 0.0, 'total_turnover': 0.0, 'max_chg': -999,
        'min_chg': 999, 'limit_up_list': [],
    })

    # Stocks for heat ranking (collect all for post-processing)
    all_stock_records = []

    for s in all_stocks:
        chg = float(s.get('changepercent', 0) or 0)
        amt = float(s.get('amount', 0) or 0)
        code = str(s.get('code', ''))
        name = str(s.get('name', ''))
        price = float(s.get('trade', 0) or 0)
        turnover = float(s.get('turnoverratio', 0) or 0)
        volume = float(s.get('volume', 0) or 0)
        total_amt += amt

        # Up/Down/Flat
        if chg > 0:
            up += 1
        elif chg < 0:
            down += 1
        else:
            flat += 1

        # Board and limit-up detection
        board, limit_pct = classify_board(code)
        limit_threshold = limit_pct - 0.5

        is_limit_up = chg >= limit_threshold
        is_limit_down = chg <= -limit_threshold

        if is_limit_up:
            limit_up += 1
            limit_up_stocks.append(dict(
                code=code, name=name, change_pct=chg, board=board,
                price=price, amt=amt, turnover=turnover,
            ))
        elif is_limit_down:
            limit_down += 1
            limit_down_stocks.append(dict(
                code=code, name=name, change_pct=chg, board=board,
                price=price, amt=amt, turnover=turnover,
            ))

        # Surge/plunge (non-limit but >7%)
        if 7 <= chg < limit_threshold:
            surge.append(dict(code=code, name=name, change_pct=chg, amt=amt, price=price))
        elif -limit_threshold < chg <= -7:
            plunge.append(dict(code=code, name=name, change_pct=chg, amt=amt, price=price))

        # ── Sector classification ──
        sector = classify_stock_sector(name, SECTOR_LOOKUP_CACHE)
        sd = sector_data[sector]
        sd['total_amt'] += amt
        sd['stocks'] += 1
        sd['total_chg'] += chg
        sd['total_turnover'] += turnover
        sd['max_chg'] = max(sd['max_chg'], chg)
        sd['min_chg'] = min(sd['min_chg'], chg)
        if chg > 0:
            sd['up_stocks'] += 1
        if is_limit_up:
            sd['limit_up'] += 1
            sd['limit_up_list'].append(f'{name}({code})')
        if sector != '其他':
            pass  # tracking for all

        # ── Stock record for heat ranking ──
        all_stock_records.append(dict(
            code=code, name=name, change_pct=chg, amount=amt,
            turnover=turnover, price=price, volume=volume,
            board=board, sector=sector,
        ))

    # Sort surge/plunge
    surge.sort(key=lambda x: -x['change_pct'])
    plunge.sort(key=lambda x: x['change_pct'])

    # ── Merge zt_pool data for limit-up stocks (连板数, 所属行业) ──
    try:
        import akshare as ak
        today_str = datetime.now(CST).strftime('%Y%m%d')
        zt_df = ak.stock_zt_pool_em(date=today_str)
        if zt_df is not None and not zt_df.empty:
            zt_map = {}
            for _, row in zt_df.iterrows():
                code = str(row.get('代码', '')).strip()
                zt_map[code] = {
                    'lianban': int(row.get('连板数', 0) or 0),
                    'industry': str(row.get('所属行业', '') or ''),
                    'first_seal': str(row.get('首次封板时间', '') or ''),
                    'last_seal': str(row.get('最后封板时间', '') or ''),
                }
            for lu in limit_up_stocks:
                if lu['code'] in zt_map:
                    lu['lianban'] = zt_map[lu['code']]['lianban']
                    lu['industry'] = zt_map[lu['code']]['industry']
                    lu['first_seal'] = zt_map[lu['code']]['first_seal']
                    lu['last_seal'] = zt_map[lu['code']]['last_seal']
                else:
                    lu['lianban'] = 0
                    lu['industry'] = ''
            # Sort by lianban descending, then by board priority
            board_order = {'主板': 0, '创业板': 1, '科创板': 2, '北交所': 3, '其他': 4}
            limit_up_stocks.sort(key=lambda x: (-x['lianban'], board_order.get(x['board'], 9), -x['change_pct']))
            print(f'    zt_pool merged: {len(zt_map)} stocks with lianban data', file=sys.stderr)
    except Exception as e:
        print(f'    [warn] zt_pool merge failed: {e}', file=sys.stderr)
        for lu in limit_up_stocks:
            lu['lianban'] = 0
            lu['industry'] = ''
            lu['first_seal'] = ''
            lu['last_seal'] = ''

        # ── Fetch THS sector data ──
    _ths_sectors = _fetch_ths_industry_sectors()
    if _ths_sectors:
        print(f'    THS行业板块: {len(_ths_sectors)}个', file=sys.stderr)

    # ── Match limit-up counts to THS sectors ──
    if _ths_sectors and limit_up_stocks:
        for sr in _ths_sectors:
            sname = sr['name']
            cnt = 0
            for lu_s in limit_up_stocks:
                lu_sector = classify_stock_sector(lu_s['name'], SECTOR_LOOKUP_CACHE)
                if lu_sector == sname:
                    cnt += 1
            if cnt > 0:
                sr['limit_up'] = cnt

    # ── Compute sector ranking ──
    # Score: weighted by amount + limit_up count + avg change
    sector_ranking = []
    for sn, sd in sector_data.items():
        if sd['stocks'] < 2:  # ignore tiny sectors
            continue
        avg_chg = sd['total_chg'] / max(sd['stocks'], 1)
        # Composite score: amount weight (normalized) + limit_up bonus + avg chg
        sector_ranking.append(dict(
            name=sn,
            total_amt=sd['total_amt'],
            stock_count=sd['stocks'],
            up_count=sd['up_stocks'],
            limit_up=sd['limit_up'],
            avg_chg=round(avg_chg, 2),
            limit_up_list=sd['limit_up_list'][:10],
            max_chg=sd['max_chg'],
            min_chg=sd['min_chg'],
        ))
    # Sort by total amount descending (capital inflow proxy)
    sector_ranking.sort(key=lambda x: -x['total_amt'])

    # ── Hot stock ranking (东方财富人气榜) ──
    # 直接从东方财富人气榜API获取真实排名（基于用户搜索量、点击量、交易次数）
    # 然后合并新浪的行情数据（价格、涨幅、换手率、成交额）
    em_rank = _fetch_em_hot_rank()
    hot_stocks = []
    stock_by_code = {s['code']: s for s in all_stock_records}
    # 把人气排名附加到股票数据上
    # em_rank format: [(code, full_code, rank_change, his_rank_change), ...]
    for rank_pos, item in enumerate(em_rank, 1):
        code, _, rc, his_rc = item
        record = stock_by_code.get(code)
        if record:
            record['heat_score'] = rank_pos
            record['rank_change'] = rc  # 排名变化
            record['his_rank_change'] = his_rc
            record['em_rank'] = rank_pos
            hot_stocks.append(record)
    # 用我们自己的公式补全未在人气榜上的股票（作为排名延伸）
    if not hot_stocks:
        # Fallback: 换手率主导的热度公式
        for sr in all_stock_records:
            tr = sr['turnover'] or 0
            amt = sr['amount'] or 0
            amt_norm = (amt / 1e8) ** 0.3
            sr['heat_score'] = round((tr ** 0.6) * amt_norm, 2)
        hot_stocks = sorted(all_stock_records, key=lambda x: -x['heat_score'])

    return dict(
        total=len(all_stocks),
        up=up, down=down, flat=flat,
        limit_up=limit_up, limit_down=limit_down,
        total_amt=total_amt,
        limit_up_stocks=limit_up_stocks,
        limit_down_stocks=limit_down_stocks,
        surge=surge[:12],
        plunge=plunge[:12],
        sector_ranking=sector_ranking,
        ths_sectors=_ths_sectors,
        hot_stocks=hot_stocks,
        all_record_count=len(all_stock_records),
    )


def get_market_prefix(code):
    """Get market prefix (沪/深/创/科/北) from stock code."""
    if code.startswith(('600', '601', '603', '605')):
        return '沪'
    elif code.startswith(('000', '001', '002', '20')):
        return '深'
    elif code.startswith(('300', '301')):
        return '创'
    elif code.startswith(('688', '689')):
        return '科'
    elif code.startswith(('8', '4', '920')):
        return '北'
    return ''


# ═══════════════════════════════════════════
# 3. 涨停梯队分组
# ═══════════════════════════════════════════

BOARD_DISPLAY_ORDER = ['主板', '创业板', '科创板', '北交所', '其他']


def group_limit_up_by_board(limit_up_stocks):
    groups = defaultdict(list)
    for s in limit_up_stocks:
        groups[s['board']].append(s)
    for b in groups:
        groups[b].sort(key=lambda x: -x['change_pct'])
    return groups


# ═══════════════════════════════════════════
# 4. 情绪判断
# ═══════════════════════════════════════════

def judge_sentiment(indices, market):
    if not indices:
        return '数据不足'
    avg_chg = sum(i['change_pct'] for i in indices) / max(len(indices), 1)
    up = market.get('up', 0)
    down = market.get('down', 1)
    ratio = up / max(down, 1)
    limit_up = market.get('limit_up', 0)
    total = up + down + market.get('flat', 0)

    # 优先用涨跌比和涨停数判断过热/普涨
    if ratio >= 3 and limit_up >= 100:
        return '🔥 过热普涨'
    if ratio >= 2 and limit_up >= 50:
        return '🔥 强势普涨'
    if ratio >= 1.5 and limit_up >= 30:
        return '📈 震荡偏强'
    if ratio >= 1.2:
        return '📊 震荡偏强'
    if ratio >= 0.8:
        return '📊 窄幅震荡'
    if ratio >= 0.5:
        return '📉 震荡偏弱'
    return '❄️ 弱势调整'


# ═══════════════════════════════════════════
# 5. 格式化
# ═══════════════════════════════════════════

def fmt_amt(v):
    v = v or 0
    if abs(v) >= 1e8:
        return f'{v/1e8:.2f}亿'
    elif abs(v) >= 1e4:
        return f'{v/1e4:.0f}万'
    else:
        return f'{v:.0f}'


def fmt_pct(v):
    return f'{v:+.2f}%'


def _now():
    return datetime.now(CST)


# ── 昨日成交额跟踪 ──
_VOL_STATE_FILE = os.path.join(BASE, 'pending', 'daily_volume_state.json')

def _read_prev_volume():
    """Read previous day's total_amt from state file. Returns (yesterday_amt, yesterday_date) or (None, None)."""
    try:
        if os.path.exists(_VOL_STATE_FILE):
            with open(_VOL_STATE_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            # Support both old format (total_amt/date) and new format (prev_amt/prev_date)
            if 'prev_amt' in data and data['prev_amt']:
                return data['prev_amt'], data.get('prev_date', data.get('date'))
            return data.get('total_amt'), data.get('date')
    except Exception:
        pass
    return None, None


def _save_today_volume(total_amt, date_str):
    """Save today's total_amt to state file for future comparison.
    Only overwrites when date changes (first run of a new day).
    """
    try:
        os.makedirs(os.path.dirname(_VOL_STATE_FILE), exist_ok=True)
        # Read current state
        curr = {}
        if os.path.exists(_VOL_STATE_FILE):
            with open(_VOL_STATE_FILE, 'r', encoding='utf-8') as f:
                curr = json.load(f)
        saved_date = curr.get('date', '')
        # Only overwrite if this is a NEW date (preserve prev data for comparison)
        if saved_date != date_str:
            with open(_VOL_STATE_FILE, 'w', encoding='utf-8') as f:
                # Shift: current becomes previous, new becomes current
                json.dump({'prev_amt': curr.get('total_amt', 0), 'prev_date': saved_date,
                           'total_amt': total_amt, 'date': date_str}, f, ensure_ascii=False)
    except Exception:
        pass


def generate_report(indices, market):
    now = _now()
    date_str = now.strftime('%Y-%m-%d')
    time_str = now.strftime('%H:%M')
    weekday = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'][now.weekday()]
    sentiment = judge_sentiment(indices, market)

    lines = []
    lines.append(f'## 📊 每日复盘 — {date_str} ({weekday})')
    lines.append(f'> 数据截至 {time_str} · 市场情绪: {sentiment}')
    lines.append('')

    # ── 1. 大盘指数 ──
    lines.append('### 📈 主要指数')
    lines.append('')
    time_str = now.strftime('%H:%M')
    weekday = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'][now.weekday()]
    sentiment = judge_sentiment(indices, market)

    lines = []
    lines.append(f'## 📊 每日复盘 — {date_str} ({weekday})')
    lines.append(f'> 数据截至 {time_str} · 市场情绪: {sentiment}')
    lines.append('')

    # ── 1. 大盘指数 ──
    lines.append('### 📈 主要指数')
    lines.append('')
    lines.append('| 指数 | 收盘价 | 涨跌幅 | 涨跌额 | 最高 | 最低 |')
    lines.append('|:---|:---:|:---:|:---:|:---:|:---:|')
    for idx in indices:
        arrow = '📕' if idx['change_pct'] >= 0 else '📗'
        lines.append(
            f'| {arrow} **{idx["name"]}** | {idx["price"]:.2f} | '
            f'{idx["change_pct"]:+.2f}% | {idx["change_amt"]:+.2f} | '
            f'{idx["high"]:.2f} | {idx["low"]:.2f} |'
        )

    lines.append('')    # ── 2. 大盘概览 ──
    if market:
        up = market.get('up', 0)
        down = market.get('down', 0)
        flat = market.get('flat', 0)
        limit_up_c = market.get('limit_up', 0)
        limit_down_c = market.get('limit_down', 0)
        total_amt = market.get('total_amt', 0)
        ratio = up / max(down, 1)
        lines.append('### 📋 大盘概览')
        lines.append('')
        lines.append(
            f'- **涨跌家数**: 📗 {up} / 📕 {down} / ⬜ {flat} '
            f'（涨跌比 {ratio:.2f}）'
        )
        lines.append(f'- **涨停/跌停**: 🚀 {limit_up_c} / 💧 {limit_down_c}')
        lines.append(f'- **沪深成交额**: {fmt_amt(total_amt)}')
        # 昨日成交额
        prev_amt, prev_date = _read_prev_volume()
        if prev_amt and prev_amt > 0 and prev_date and prev_date != date_str:
            chg = total_amt - prev_amt
            pct = (chg / prev_amt) * 100
            arrow = '📈' if chg > 0 else '📉'
            lines.append(f'  - 昨日成交额（{prev_date}）: {fmt_amt(prev_amt)} {arrow} {fmt_amt(abs(chg))} ({pct:+.2f}%)')
        # 保存今日成交额供明日对比
        _save_today_volume(total_amt, date_str)
        lines.append('')

    # ── 6. 热门个股 Top30 ──
    hot_stocks = market.get('hot_stocks', [])
    if hot_stocks:
        lines.append('<details open>')
        lines.append('<summary><strong>人气热度榜</strong></summary>')
        lines.append(f'### 🔥 人气热度榜 Top30')
        lines.append('> 东方财富人气榜 第1-100名 · 基于用户搜索量/点击量/交易次数 综合排名')
        lines.append('| 排名 | 名称 | 涨幅 | 换手率 | 成交额 | 排名变化 |')
        lines.append('|:---:|:---|:---:|:---:|:---:|:---:|')
        for i, s in enumerate(hot_stocks[:30], 1):
            arrow = '📕' if s['change_pct'] >= 0 else '📗'
            rc = s.get('rank_change', 0)
            rc_str = ''
            if rc > 0:
                rc_str = f'↑{rc}'
            elif rc < 0:
                rc_str = f'↓{abs(rc)}'
            else:
                rc_str = '→'
            lines.append(
                f'| **{i}** | <a href="/stock/{s['code']}" target="_blank">{s['name']}</a> | {arrow} {s['change_pct']:+.2f}% | '
                f'{s["turnover"]:.2f}% | {fmt_amt(s["amount"])} | '
                f'{rc_str} |'
            )
        lines.append('')

    # ── 4. 涨停梯队 ──
    limit_up_stocks = market.get('limit_up_stocks', [])
    if limit_up_stocks:
        # Group by lianban (连板数) like 涨停天梯
        lianban_groups = {}
        for s in limit_up_stocks:
            lb = s.get('lianban', 0)
            lianban_groups.setdefault(lb, []).append(s)
        
        # Sort: higher lianban first
        sorted_lb = sorted(lianban_groups.keys(), reverse=True)
        total_limit = len(limit_up_stocks)
        lines.append('</details>')
        lines.append('<details open>')
        lines.append('<summary><strong>涨停梯队</strong></summary>')
        lines.append(f'### 🚀 涨停梯队 (共 {total_limit} 只)')
        lines.append('')
        for lb in sorted_lb:
            stocks = lianban_groups[lb]
            # Within same lianban, sort by change_pct desc
            stocks.sort(key=lambda x: -x['change_pct'])
            
            label = f'{lb}连板' if lb > 0 else '首板'
            lines.append(f'<details open>')
            lines.append(f'<summary><strong>{label}</strong> ({len(stocks)}只)</summary>')
            lines.append(f'<div class="zt-grid">')
            for s in stocks:
                mkt = get_market_prefix(s['code'])
                chg_fmt = f'{s["change_pct"]:+.2f}%'
                ind = s.get('industry', '')
                # Format seal time
                first_seal = s.get('first_seal', '')
                seal_str = ''
                if first_seal and len(first_seal) >= 4:
                    h, m = first_seal[:2], first_seal[2:4]
                    seal_str = ' %s:%s' % (h, m)
                lines.append(f'<span class="zt-item zt-{mkt}"><a href="/stock/{s["code"]}" target="_blank">{mkt} {s["name"]}</a> {chg_fmt} {ind}{seal_str}</span>')
            lines.append(f'</div>')
            lines.append('</details>')
            lines.append('')
    else:
        lines.append('### 🚀 涨停梯队')
        lines.append('> 今日无涨停个股')
        lines.append('')

    # ── 3. 强势板块梯队（按成交额+涨停家数综合排序）──
    ths_sectors = market.get('ths_sectors', [])
    sector_ranking = market.get('sector_ranking', [])
    sectors_to_show = ths_sectors if ths_sectors else sector_ranking
    if sectors_to_show:
        # Normalize: ensure change_pct exists (THS uses this; keyword-based uses avg_chg)
        for sr in sectors_to_show:
            if 'change_pct' not in sr and 'avg_chg' in sr:
                sr['change_pct'] = sr['avg_chg']
            if 'net_inflow' not in sr:
                sr['net_inflow'] = 0
            if 'leader_name' not in sr:
                sr['leader_name'] = ''
        lines.append('<details open>')
        lines.append('<summary><strong>强势板块梯队</strong></summary>')
        lines.append('### 🔥 强势板块梯队 (Top 10)')
        lines.append('> 同花顺行业板块 按成交额排序 含主力净流入和领涨龙头')
        lines.append('')
        lines.append('| 板块 | 涨幅 | 成交额 | 净流入 | 涨跌比 | 涨停数 | 领涨股 |')
        lines.append('|:---:|:---:|:---:|:---:|:---:|:---:|:---|')
        for sr in sectors_to_show[:10]:
            arrow = '\U0001f4d5' if sr['change_pct'] >= 0 else '\U0001f4d7'
            try:
                ratio = f"{sr['up_count']}/{sr['down_count']}"
            except (KeyError, TypeError):
                ratio = '--'
            leader = sr.get('leader_name', '')
            if leader and sr.get('leader_pct', 0) != 0:
                l_arrow = '\U0001f4d5' if sr['leader_pct'] >= 0 else '\U0001f4d7'
                leader_info = f'{leader} {l_arrow} {sr["leader_pct"]:+.2f}%'
            else:
                leader_info = leader or '--'
            lu = sr.get('limit_up', 0)
            lines.append(
                f'| **{sr["name"]}** | {arrow} {sr["change_pct"]:+.2f}% | '
                f'{fmt_amt(sr["total_amt"])} | '
                f'{fmt_amt(sr.get("net_inflow", 0))} | '
                f'{ratio} | {lu} | {leader_info} |'
            )
        lines.append('')

    # ── 5. 异动股票 ──
    surge = market.get('surge', [])
    plunge = market.get('plunge', [])
    if surge or plunge:
        
        lines.append('</details>')
        lines.append('<details open>')
        lines.append('<summary><strong>盘中异动</strong></summary>')
        lines.append('### ⚡ 盘中异动')
        lines.append('')
        if surge:
            lines.append('**📗 大幅拉升 (涨7% ~ 涨停):**')
            for s in surge[:8]:
                lines.append(f'- <a href="/stock/{s["code"]}" target="_blank">{s["name"]}({s["code"]})</a> {s["change_pct"]:+.2f}%')
        lines.append('')
        if plunge:
            lines.append('**📕 大幅下挫 (跌7% ~ 跌停):**')
            for s in plunge[:8]:
                lines.append(f'- <a href="/stock/{s["code"]}" target="_blank">{s["name"]}({s["code"]})</a> {s["change_pct"]:.2f}%')
        lines.append('')

    # ── 7. 今日小结 ──
    
        lines.append('</details>')
        lines.append('---')
        lines.append('**💰 今日小结**')
    if market:
        up = market.get('up', 0)
        down = market.get('down', 0)
        if up > down * 2:
            mood = '普涨'
        elif up > down:
            mood = '偏强'
        elif abs(up - down) < max(up, down, 1) * 0.3:
            mood = '分化'
        else:
            mood = '偏弱'
        lines.append(
            f'> 今日市场{mood}，涨跌比 {up}:{down}，'
            f'{market.get("limit_up", 0)}只涨停，'
            f'成交额 {fmt_amt(market.get("total_amt", 0))}。'
        )
        lines.append('> 数据来源: 新浪财经 · 腾讯证券')
        lines.append(f'> 生成时间: {date_str} {time_str}')
        lines.append('> ⚠️ 仅供参考，不构成投资建议')

    return '\n'.join(lines)


# ═══════════════════════════════════════════
# 6. 推送
# ═══════════════════════════════════════════

def load_config():
    if not os.path.exists(CONFIG_FILE):
        return {'wecom_webhooks': [], 'push_enabled': False}
    try:
        with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
            cfg = json.load(f)
        if 'wecom_webhook' in cfg and 'wecom_webhooks' not in cfg:
            cfg['wecom_webhooks'] = [cfg['wecom_webhook']] if cfg.get('wecom_webhook') else []
        return cfg
    except Exception:
        return {'wecom_webhooks': [], 'push_enabled': False}


def write_log(entry_type, status, summary):
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        now = _now()
        log_file = os.path.join(LOG_DIR, f"{now.strftime('%Y-%m-%d')}.log")
        ts = now.strftime('%H:%M:%S')
        with open(log_file, 'a', encoding='utf-8') as f:
            f.write(f'[{ts}] [{entry_type}] [{status}] {summary}\n')
    except Exception:
        pass


_HISTORY_DIR = os.path.join(LOG_DIR, 'daily_review')  # wecomlog/daily_review/
_HISTORY_RETENTION_DAYS = 30


def save_pending(content):
    try:
        os.makedirs(PENDING_DIR, exist_ok=True)
        with open(PENDING_FILE, 'w', encoding='utf-8') as f:
            f.write(content)
    except Exception:
        pass
    # Save dated copy to history
    try:
        os.makedirs(_HISTORY_DIR, exist_ok=True)
        today = datetime.now(timezone(timedelta(hours=8))).strftime('%Y-%m-%d')
        history_file = os.path.join(_HISTORY_DIR, f'{today}.md')
        with open(history_file, 'w', encoding='utf-8') as f:
            f.write(content)
        # Clean up files older than retention period
        cutoff = time.time() - _HISTORY_RETENTION_DAYS * 86400
        for fname in os.listdir(_HISTORY_DIR):
            fpath = os.path.join(_HISTORY_DIR, fname)
            if os.path.isfile(fpath) and os.path.getmtime(fpath) < cutoff:
                os.remove(fpath)
    except Exception:
        pass


def chunk_for_wecom(content, max_bytes=4000):
    if len(content.encode('utf-8')) <= max_bytes:
        return [content]
    lines = content.split('\n')
    chunks, buf = [], []
    for line in lines:
        test = '\n'.join(buf + [line])
        if len(test.encode('utf-8')) > max_bytes and buf:
            chunks.append('\n'.join(buf))
            buf = [line]
        else:
            buf.append(line)
    if buf:
        chunks.append('\n'.join(buf))
    if len(chunks) > 1:
        chunks = [c + f'\n\n*--- 每日复盘 第 {i+1}/{len(chunks)} 页 ---*'
                  for i, c in enumerate(chunks)]
    return chunks


def send_wecom_all(webhook_urls, content):
    import requests as rq
    chunks = chunk_for_wecom(content)
    if not webhook_urls:
        write_log('daily_review', 'SKIP', 'no webhooks configured')
        return
    ok_count = fail_count = 0
    for url in webhook_urls:
        for i, chunk in enumerate(chunks):
            payload = {'msgtype': 'markdown', 'markdown': {'content': chunk}}
            try:
                r = rq.post(url, json=payload, timeout=10)
                r.raise_for_status()
                if r.json().get('errcode') == 0:
                    ok_count += 1
                else:
                    fail_count += 1
            except Exception:
                fail_count += 1
            time.sleep(0.5)
    status = 'OK' if fail_count == 0 else 'PARTIAL' if ok_count > 0 else 'FAIL'
    write_log('daily_review', status, f'{len(chunks)}段 · {ok_count}成功/{fail_count}失败')


# ═══════════════════════════════════════════
# 7. 主入口
# ═══════════════════════════════════════════

def main():
    dry_run = '--dry' in sys.argv
    output_json = '--json' in sys.argv

    print('[daily_review] 开始采集数据...', file=sys.stderr)

    # Step 1: 指数
    print('  → 获取指数行情...', file=sys.stderr)
    indices = fetch_indices()
    for idx in indices:
        print(f'    {idx["name"]}: {idx["price"]:.2f} ({idx["change_pct"]:+.2f}%)', file=sys.stderr)

    # Step 2: 全市场数据
    print('  → 获取全市场数据（分页采集）...', file=sys.stderr)
    market = fetch_market_data(max_pages=53)
    if market:
        sr = market.get('sector_ranking', [])
        hs = market.get('hot_stocks', [])
        print(
            f'    涨{market["up"]} 跌{market["down"]} 平{market["flat"]} '
            f'涨停{market["limit_up"]} 跌停{market["limit_down"]}',
            file=sys.stderr
        )
        print(f'    成交额 {fmt_amt(market["total_amt"])}', file=sys.stderr)
        print(f'    板块 {len(sr)}个 · 热门股 {len(hs)}只', file=sys.stderr)
    else:
        print('    ⚠️ 市场数据为空', file=sys.stderr)

    if output_json:
        print(json.dumps({
            'indices': indices,
            'sector_ranking': sr[:10] if market else [],
            'hot_stocks_top': hs[:30] if market else [],
        }, ensure_ascii=False, indent=2))
        return

    print('\n  → 生成复盘简报...\n', file=sys.stderr)
    report = generate_report(indices, market)
    print(report)

    save_pending(report)

    if dry_run:
        print('\n[dry-run] 不推送至 WeCom', file=sys.stderr)
        return

    config = load_config()
    webhooks = config.get('wecom_webhooks', [])
    if webhooks and config.get('push_enabled', True):
        send_wecom_all(webhooks, report)
    else:
        write_log('daily_review', 'SKIP', 'push disabled or no webhooks')




if __name__ == '__main__':
    import requests
    main()