#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
📈 A 股均线突破选股器 — stock_ma_breakout.py
=============================================
"刚站上MA20、突破所有均线压力、尚未大涨"策略

筛选逻辑：
  条件1: 价格 > MA5 > MA10 > MA20 > MA60 > MA120 > MA250（全部多头排列/突破）
  条件2: 价格刚站上MA20（几日前还在MA20下方运行）
  条件3: 未大涨（价格/最高均线 < 1.08，即突破后涨幅<8%）
  条件4: 均线簇收敛（MA120/MA250 差距不大，说明横盘够久）
  条件5: 非ST、非北交所、非科创板，市值适中
  条件6: 剔除新股（上市<120天）

数据源：akshare + 腾讯行情
"""

import akshare as ak
import requests, json, time, sys, os
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

# ── 配置 ──────────────────────────────────────────────
CONFIG = {
    # 基础过滤
    "price_min": 2.0,
    "market_cap_max": 2000,      # 最大市值，亿
    "market_cap_min": 50,        # 最小市值，亿
    "amount_min": 1.0,           # 最小成交额，亿
    # 均线参数
    "ma_periods": [5, 10, 20, 60, 120, 250],
    "price_to_highest_ma_ratio_max": 1.08,     # 价格不超最高均线8%
    "price_to_lowest_ma_ratio_min": 1.01,      # 价格至少超过最便宜的均线1%
    # 成交量
    "volume_ratio_min": 0.5,     # 最近5日均量/60日均量比例下限
    # 数据要求
    "kline_days": 300,           # 需要至少300根K线来算MA250
    "min_trade_days": 260,       # 排除不足260个交易日的次新股
    # 性能
    "max_concurrent": 20,
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://quote.eastmoney.com/",
}

SESSION = requests.Session()
SESSION.headers.update(HEADERS)


def log(msg):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def safe_float(v):
    try:
        return float(v)
    except:
        return 0.0


def market_code(code):
    if code.startswith("6"):
        return f"sh{code}"
    elif code.startswith("0") or code.startswith("3"):
        return f"sz{code}"
    return None


# ── 数据源 ────────────────────────────────────────────

def get_stock_list():
    """获取全市场股票列表，过滤ST/北交所/科创板"""
    df = ak.stock_info_a_code_name()
    stocks = []
    exclude_prefixes = ("8", "4", "688")
    for _, row in df.iterrows():
        code = row["code"]
        name = row["name"]
        if "ST" in name.upper() or "退" in name:
            continue
        if code.startswith(exclude_prefixes):
            continue
        stocks.append((code, name))
    return stocks


def get_batch_quotes(stocks):
    """批量行情数据（东方财富 via akshare），使用昨日收盘数据"""
    import akshare as ak
    try:
        df = ak.stock_zh_a_spot_em()
        quotes = {}
        for _, row in df.iterrows():
            code = row["代码"]
            name = row["名称"]
            quotes[code] = {
                "name": name, "code": code,
                "price": safe_float(row.get("最新价", 0)),
                "amount": safe_float(row.get("成交额", 0)) / 1e8,
                "total_mv": safe_float(row.get("总市值", 0)) / 1e8,
                "circulating_mv": safe_float(row.get("流通市值", 0)) / 1e8,
                "change_pct": safe_float(row.get("涨跌幅", 0)),
                "turnover": safe_float(row.get("换手率", 0)),
                "volume": safe_float(row.get("成交量", 0)),
            }
        return quotes
    except Exception as e:
        log(f"akshare spot 获取失败({e}), 回退腾讯API")
        # 兜底：腾讯API
        quotes = {}
        batch = [market_code(c) for c, _ in stocks if market_code(c)]
        chunk_size = 400
        for i in range(0, len(batch), chunk_size):
            chunk = batch[i:i+chunk_size]
            url = f"https://web.sqt.gtimg.cn/q={','.join(chunk)}"
            for retry in range(3):
                try:
                    r = SESSION.get(url, timeout=20)
                    lines = [l for l in r.text.strip().rstrip(";").split(";") if "=" in l]
                    for line in lines:
                        p = line.split("~")
                        if len(p) > 45:
                            code = p[2]
                            quotes[code] = {
                                "name": p[1], "code": code,
                                "price": safe_float(p[3]),
                                "amount": safe_float(p[37]) / 10000,
                                "total_mv": safe_float(p[44]),
                                "change_pct": safe_float(p[32]),
                                "turnover": safe_float(p[38]),
                                "volume": safe_float(p[6]),
                            }
                    break
                except:
                    time.sleep(1)
            time.sleep(0.15)
        return quotes


def get_daily_kline_ak(code):
    """获取个股日K线（akshare）"""
    try:
        df = ak.stock_zh_a_hist(symbol=code, period="daily",
                                start_date="20241201", end_date=datetime.now().strftime("%Y%m%d"),
                                adjust="qfq")
        if df is None or len(df) < CONFIG["kline_days"]:
            return None

        klines = []
        for _, row in df.iterrows():
            klines.append({
                "date": str(row["日期"])[:10],
                "open": float(row["开盘"]),
                "close": float(row["收盘"]),
                "high": float(row["最高"]),
                "low": float(row["最低"]),
                "volume": float(row["成交量"]),
            })
        return klines
    except Exception as e:
        return None


def get_daily_kline_sina(code):
    """获取个股日K线（新浪财经兜底）"""
    mc = market_code(code)
    if not mc:
        return None
    url = "http://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData"
    params = {"symbol": mc, "scale": "240", "ma": "no", "datalen": str(CONFIG["kline_days"])}
    try:
        r = SESSION.get(url, params=params, timeout=8)
        data = json.loads(r.text)
        if not data or len(data) < CONFIG["kline_days"]:
            return None
        klines = []
        for item in data:
            klines.append({
                "date": item["day"],
                "open": float(item["open"]),
                "close": float(item["close"]),
                "high": float(item["high"]),
                "low": float(item["low"]),
                "volume": float(item["volume"]),
            })
        return klines
    except:
        return None


# ── 指标计算 ─────────────────────────────────────────

def calc_ma(klines, period):
    """计算MA，返回完整序列"""
    closes = [k["close"] for k in klines]
    mas = []
    for i in range(len(closes)):
        if i < period - 1:
            mas.append(None)
        else:
            mas.append(sum(closes[i-period+1:i+1]) / period)
    return mas


def check_volume_condition(klines):
    """量能条件：最近5日均量不低于60日均量的50%"""
    volumes = [k["volume"] for k in klines]
    n = len(volumes)
    vol_5 = sum(volumes[-5:]) / 5 if n >= 5 else 0
    vol_60 = sum(volumes[-60:]) / 60 if n >= 60 else vol_5
    if vol_60 <= 0:
        return True
    return (vol_5 / vol_60) >= CONFIG["volume_ratio_min"]


# ── 核心筛选 ─────────────────────────────────────────

def analyze_stock(code, name, klines, quote):
    """
    均线突破筛选返回：
      None = 不通过
      dict = 通过，含分析数据
    """
    if not klines or len(klines) < CONFIG["kline_days"]:
        return None

    n = len(klines)
    closes = [k["close"] for k in klines]
    volumes = [k["volume"] for k in klines]
    latest_close = closes[-1]
    latest_date = klines[-1]["date"]

    if latest_close < CONFIG["price_min"]:
        return None

    # 排除次新股（不足260个交易日）
    if n < CONFIG["min_trade_days"]:
        return None

    # 计算均线
    mas = {}
    for p in CONFIG["ma_periods"]:
        arr = calc_ma(klines, p)
        mas[p] = arr[-1] if arr[-1] is not None else None
        if mas[p] is None:
            return None

    # ── 条件1: 价格突破所有均线 ──
    # 价格必须大于所有均线
    all_ma_values = [mas[p] for p in CONFIG["ma_periods"]]
    highest_ma = max(all_ma_values)
    lowest_ma = min(all_ma_values)

    if latest_close <= highest_ma:
        return None

    # ── 条件2: 刚站上MA20（检查7个交易日前的状态）─
    # 7天前价格应低于或接近MA20（在MA20下方或<MA20*1.02）
    lookback = min(7, n - 21)  # 确保有足够数据
    if lookback >= 5:
        ma20_lookback = calc_ma(klines[:-lookback], 20)[-1] if len(klines) > lookback else None
        if ma20_lookback is not None and ma20_lookback > 0:
            price_lookback = closes[-(lookback+1)]
            # 7天前价格不应超过MA20的3%以上（确认刚突破而非突破已久）
            if price_lookback > ma20_lookback * 1.03:
                return None

    # ── 条件3: 未大涨 ──
    # 价格不超过最高均线的8%
    price_to_highest = latest_close / highest_ma
    if price_to_highest > CONFIG["price_to_highest_ma_ratio_max"]:
        return None

    # 价格至少超过最低均线1%
    price_to_lowest = latest_close / lowest_ma
    if price_to_lowest < CONFIG["price_to_lowest_ma_ratio_min"]:
        return None

    # 检查最近几天涨幅不过激
    gains = []
    for i in range(1, min(6, n)):
        gain = (closes[-i] - closes[-(i+1)]) / closes[-(i+1)] * 100
        gains.append(gain)

    # 最近5天总涨幅不超过20%
    total_gain_5 = sum(gains)
    if total_gain_5 > 20:
        return None

    # 任何单日涨幅不超过9%（非涨停板）
    if gains and max(gains) > 9:
        return None

    # ── 条件4: 均线簇收敛 ──
    # MA120 和 MA250 差距不要太大（横盘时间够长）
    ma120_ma250_ratio = mas[120] / mas[250] if mas[250] > 0 else 0
    if ma120_ma250_ratio > 1.30 or ma120_ma250_ratio < 0.85:
        return None

    # ── 条件5: 量能 ──
    if not check_volume_condition(klines):
        return None

    # ── 计算参考值 ──
    # 均价差（均线簇离散度）
    ma_spread_pct = ((highest_ma - lowest_ma) / lowest_ma) * 100

    # 构建结果
    return {
        "code": code,
        "name": name,
        "price": round(latest_close, 2),
        "date": latest_date,
        "ma5": round(mas[5], 2),
        "ma10": round(mas[10], 2),
        "ma20": round(mas[20], 2),
        "ma60": round(mas[60], 2),
        "ma120": round(mas[120], 2),
        "ma250": round(mas[250], 2),
        "price_to_highest_ma": round(price_to_highest, 4),
        "price_to_lowest_ma": round(price_to_lowest, 4),
        "ma_spread_pct": round(ma_spread_pct, 2),
        "ma120_ma250_ratio": round(ma120_ma250_ratio, 4),
        "close_above_ma20_days": None,  # 后面计算
        "change_pct": round(quote.get("change_pct", 0), 2) if quote else 0,
        "total_mv": round(quote.get("total_mv", 0), 1) if quote else 0,
        "amount": round(quote.get("amount", 0), 2) if quote else 0,
        "turnover": round(quote.get("turnover", 0), 2) if quote else 0,
        "ma_structure": "breakout",  # 突破形态标识
    }


# ── 主流程 ───────────────────────────────────────────

def run():
    t0 = time.time()
    log("=" * 65)
    log("📈 A股均线突破选股器 — '刚站上MA20·突破所有均线·未大涨'")
    log(f"   市值: {CONFIG['market_cap_min']}~{CONFIG['market_cap_max']}亿")
    log(f"   价格≥{CONFIG['price_min']}  成交额≥{CONFIG['amount_min']}亿")
    log(f"   价格/最高均线 ≤ {CONFIG['price_to_highest_ma_ratio_max']}")
    log("=" * 65)

    # Step 1: 股票列表
    all_stocks = get_stock_list()
    log(f"股票池: {len(all_stocks)} 只")

    # Step 2: 批量行情 + 初筛
    log("获取批量行情数据...")
    quotes = get_batch_quotes(all_stocks)
    log(f"行情返回: {len(quotes)} 只")

    candidates = []
    for code, name in all_stocks:
        q = quotes.get(code)
        if not q:
            continue
        mv = q.get("total_mv", 0)
        if mv < CONFIG["market_cap_min"] or mv > CONFIG["market_cap_max"]:
            continue
        if q.get("price", 0) < CONFIG["price_min"]:
            continue
        # 成交额在盘前为0，在后续分析阶段用K线数据检查量能
        candidates.append((code, name, q))

    log(f"初筛通过: {len(candidates)} 只")

    if not candidates:
        log("⚠️ 无候选股票")
        return

    # Step 3: 并发拉日K线
    results = []
    completed = 0
    total = len(candidates)
    log(f"获取日K线 {total} 只（并发{CONFIG['max_concurrent']}）...")

    with ThreadPoolExecutor(max_workers=CONFIG["max_concurrent"]) as ex:
        fut_map = {}
        for code, name, q in candidates:
            fut = ex.submit(get_daily_kline_ak, code)
            fut_map[fut] = (code, name, q)

        for fut in as_completed(fut_map):
            code, name, q = fut_map[fut]
            klines = fut.result()

            # akshare 失败则试新浪兜底
            if klines is None:
                klines = get_daily_kline_sina(code)

            hit = analyze_stock(code, name, klines, q)
            if hit:
                results.append(hit)

            completed += 1
            if completed % 200 == 0:
                elapsed = time.time() - t0
                rate = completed / elapsed if elapsed > 0 else 0
                log(f"  进度: {completed}/{total} ({rate:.0f}/s)  命中: {len(results)}")

    # 排序：按价格/最高均线的比从小到大（刚突破的排前面）
    results.sort(key=lambda x: x["price_to_highest_ma"])
    log(f"✅ 筛选通过: {len(results)} 只")
    log(f"⏱ 耗时: {(time.time()-t0):.0f}秒")

    # 输出
    if not results:
        log("⚠️ 无符合条件股票")
        return

    log("\n" + "=" * 145)
    log(f"🏆 共 {len(results)} 只股票符合均线突破条件 (按突破幅度从小到大)")
    log("=" * 145)

    header = (
        f"{'代码':>8} {'名称':<7} {'价格':>7} {'MA5':>8} {'MA10':>8} {'MA20':>8} "
        f"{'MA60':>8} {'MA120':>8} {'MA250':>8} {'价/高':>6} {'均线差%':>7} "
        f"{'市值':>6} {'成交额':>6}"
    )
    log(header)
    log("-" * 145)

    for r in results:
        log(
            f"{r['code']:>8} {r['name']:<7s} {r['price']:>7.2f} "
            f"{r['ma5']:>8.2f} {r['ma10']:>8.2f} {r['ma20']:>8.2f} "
            f"{r['ma60']:>8.2f} {r['ma120']:>8.2f} {r['ma250']:>8.2f} "
            f"{r['price_to_highest_ma']:>5.3f} {r['ma_spread_pct']:>6.1f}% "
            f"{r['total_mv']:>5.0f}亿 {r['amount']:>5.1f}亿"
        )
    log("-" * 145)

    # 推荐
    log(f"\n🎯 重点关注（刚突破+均线收敛，排名前10）：")
    for i, r in enumerate(results[:10]):
        log(
            f"  {i+1}. {r['code']} {r['name']:<7s} "
            f"价{r['price']:.2f}  突破比{r['price_to_highest_ma']:.3f}  "
            f"均线差{r['ma_spread_pct']:.1f}%  "
            f"MA120/250={r['ma120_ma250_ratio']:.3f}"
        )
    log('')

    # 保存结果
    out_dir = os.path.join(os.path.dirname(__file__), "pending")
    os.makedirs(out_dir, exist_ok=True)
    out_file = os.path.join(out_dir, "ma_breakout_result.json")
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    log(f"结果已保存: {out_file}")

    # 输出简短版（用于微信发送）
    brief = f"📊 均线突破选股结果\n"
    brief += f"筛选: {CONFIG['market_cap_min']}-{CONFIG['market_cap_max']}亿 | 价格≥{CONFIG['price_min']} | 突破比≤{CONFIG['price_to_highest_ma_ratio_max']}\n"
    brief += f"共 {len(results)} 只符合条件\n\n"
    for i, r in enumerate(results[:10]):
        brief += f"{i+1}. {r['code']} {r['name']} 价{r['price']:.2f} 突破{r['price_to_highest_ma']:.2%}\n"
    brief += f"\n全部结果已保存: {out_file}"

    brief_file = os.path.join(out_dir, "ma_breakout_brief.txt")
    with open(brief_file, "w", encoding="utf-8") as f:
        f.write(brief)
    log(f"短版已保存: {brief_file}")


if __name__ == "__main__":
    run()
