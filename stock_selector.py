#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
📈 A 股形态选股器 — stock_selector.py
=====================================
多策略选股框架，当前支持：
  1. bullish-3candle  — "三连阳+均线多头"
  2. ma-breakout      — "刚站上MA20·突破所有均线·未大涨"

用法：
  python stock_selector.py                              # 默认策略1
  python stock_selector.py --strategy bullish-3candle    # 策略1
  python stock_selector.py --strategy ma-breakout        # 策略2
  python stock_selector.py --list                        # 列出策略

数据源：新浪/akshare(日K) + 腾讯财经(批量行情)
"""

import requests, json, time, sys, os, argparse
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

# ═══════════════════════════════════════════════════════
#  全局工具
# ═══════════════════════════════════════════════════════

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


def get_stock_list(exclude_st=True, exclude_bj=True, exclude_kcb=True):
    """获取全市场股票列表"""
    import akshare as ak
    df = ak.stock_info_a_code_name()
    stocks = []
    for _, row in df.iterrows():
        code = row["code"]
        name = row["name"]
        if exclude_st and "ST" in name.upper():
            continue
        if exclude_bj and (code.startswith("8") or code.startswith("4")):
            continue
        if exclude_kcb and code.startswith("688"):
            continue
        stocks.append((code, name))
    return stocks


def get_batch_quotes(stocks):
    """批量行情（腾讯财经），分批次"""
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
                            "circulating_mv": safe_float(p[45]) if len(p) > 45 else 0,
                            "turnover": safe_float(p[38]),
                            "pe": safe_float(p[39]),
                            "change_pct": safe_float(p[32]),
                        }
                break
            except:
                time.sleep(1)
        time.sleep(0.15)
    return quotes


def get_daily_kline(code, lookback=300):
    """获取个股日K线，akshare主推 + 新浪兜底"""
    # 优先 akshare
    import akshare as ak
    try:
        end = datetime.now().strftime("%Y%m%d")
        start = (datetime.now() - timedelta(days=lookback + 60)).strftime("%Y%m%d")
        df = ak.stock_zh_a_hist(symbol=code, period="daily",
                                start_date=start, end_date=end, adjust="qfq")
        if df is not None and len(df) >= lookback:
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
            return klines  # 最新的在最后
    except:
        pass

    # 兜底：新浪财经
    mc = market_code(code)
    if not mc:
        return None
    url = "http://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData"
    params = {"symbol": mc, "scale": "240", "ma": "no", "datalen": str(lookback)}
    try:
        r = SESSION.get(url, params=params, timeout=8)
        data = json.loads(r.text)
        if data and len(data) >= lookback:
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
        pass
    return None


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


def running_avg_volume(klines, period):
    """滚动均量"""
    volumes = [k["volume"] for k in klines]
    n = len(volumes)
    avg = []
    for i in range(n):
        if i < period - 1:
            avg.append(None)
        else:
            avg.append(sum(volumes[i-period+1:i+1]) / period)
    return avg


# ═══════════════════════════════════════════════════════
#  策略1：三连阳 + 均线多头
# ═══════════════════════════════════════════════════════

STRATEGY_BULLISH_3CANDLE = {
    "id": "bullish-3candle",
    "name": "三连阳+均线多头",
    "desc": "连续3根阳线 + MA5>MA10>MA20>MA30 + MA5/MA60 < 1.2",
    "config": {
        "market_cap_min": 50,
        "market_cap_max": 500,
        "amount_min": 1.0,
        "price_min": 2.0,
        "ma_periods": [5, 10, 20, 30, 60],
        "ma5_ma60_ratio_max": 1.19,
        "consecutive_bullish": 3,
        "daily_volume_lookback": 300,
        "min_kline_count": 65,
        "max_concurrent": 30,
    },
}


def filter_bullish_3candle(code, name, klines, quote, cfg):
    """策略1筛选：三连阳 + 多头 + 乖离限制"""
    if not klines:
        return None
    n = len(klines)
    if n < cfg["min_kline_count"]:
        return None

    # 三连阳
    for i in range(1, cfg["consecutive_bullish"] + 1):
        k = klines[-i]
        if k["close"] <= k["open"]:
            return None

    # 均线多头 MA5 > MA10 > MA20 > MA30
    periods = [5, 10, 20, 30]
    mas = {}
    for p in periods:
        m = calc_ma(klines, p)
        mas[p] = m[-1]
        if mas[p] is None:
            return None
    if not (mas[5] > mas[10] > mas[20] > mas[30]):
        return None

    # MA5/MA60 < 1.2
    ma5 = calc_ma(klines, 5)[-1]
    ma60 = calc_ma(klines, 60)[-1]
    if ma5 is None or ma60 is None or ma60 <= 0:
        return None
    if (ma5 / ma60) >= cfg["ma5_ma60_ratio_max"]:
        return None

    # 价格过滤
    if klines[-1]["close"] < cfg["price_min"]:
        return None

    # 完整MA计算用于展示
    all_mas = {}
    for p in cfg["ma_periods"]:
        m = calc_ma(klines, p)
        all_mas[p] = round(m[-1], 2) if m[-1] is not None else None

    return {
        "code": code,
        "name": name,
        "price": round(klines[-1]["close"], 2),
        "strategy": "bullish-3candle",
        "ma5": all_mas[5],
        "ma10": all_mas[10],
        "ma20": all_mas[20],
        "ma30": all_mas[30],
        "ma60": all_mas[60],
        "ma5_ma60_ratio": round(all_mas[5] / all_mas[60], 4) if all_mas[5] and all_mas[60] else None,
        "change_pct": round(quote.get("change_pct", 0), 2) if quote else 0,
        "amount": round(quote.get("amount", 0), 2) if quote else 0,
        "total_mv": round(quote.get("total_mv", 0), 1) if quote else 0,
        "turnover": round(quote.get("turnover", 0), 2) if quote else 0,
    }


def output_bullish_3candle(results, cfg):
    """策略1输出"""
    log("\n" + "=" * 90)
    log(f"🏆 共 {len(results)} 只股票符合三连阳+均线多头条件")
    log("=" * 90)
    header = (f"{'代码':>8} {'名称':<6} {'价格':>7} {'MA5':>8} {'MA10':>8} {'MA20':>8} "
              f"{'MA30':>8} {'MA60':>8} {'MA5/60':>7} {'成交额':>7} {'市值':>7}")
    log(header)
    log("-" * 90)
    for r in results:
        log(f"{r['code']:>8} {r['name']:<6s} {r['price']:>7.2f} "
            f"{r['ma5']:>8.2f} {r['ma10']:>8.2f} {r['ma20']:>8.2f} "
            f"{r['ma30']:>8.2f} {r['ma60']:>8.2f} {r['ma5_ma60_ratio']:>6.3f} "
            f"{r['amount']:>6.1f}亿 {r['total_mv']:>5.0f}亿")
    log("-" * 90)
    log(f"\n🎯 重点关注（MA5/MA60最小 = 刚启动不久）：")
    for r in results[:5]:
        log(f"  ★ {r['code']} {r['name']:6s}  价格:{r['price']}  "
            f"MA5/MA60:{r['ma5_ma60_ratio']:.3f}  多头:MA5>{r['ma5']}>MA10>{r['ma10']}>MA20>{r['ma20']}>MA30>{r['ma30']}")


# ═══════════════════════════════════════════════════════
#  策略2：均线突破（刚站上MA20·突破所有均线·未大涨）
# ═══════════════════════════════════════════════════════

STRATEGY_MA_BREAKOUT = {
    "id": "ma-breakout",
    "name": "均线突破",
    "desc": "突破所有均线 + 刚站上MA20 + 未大涨(<8%) + 均线收敛",
    "config": {
        "market_cap_min": 50,
        "market_cap_max": 2000,
        "amount_min": 1.0,
        "price_min": 2.0,
        "ma_periods": [5, 10, 20, 60, 120, 250],
        "price_to_highest_ma_ratio_max": 1.08,
        "price_to_lowest_ma_ratio_min": 1.01,
        "volume_ratio_min": 0.5,
        "kline_days": 300,
        "min_trade_days": 260,
        "max_concurrent": 20,
    },
}


def filter_ma_breakout(code, name, klines, quote, cfg):
    """策略2筛选：均线突破"""
    if not klines or len(klines) < cfg["kline_days"]:
        return None

    n = len(klines)
    closes = [k["close"] for k in klines]
    latest_close = closes[-1]

    if latest_close < cfg["price_min"]:
        return None

    # 排除次新股
    if n < cfg["min_trade_days"]:
        return None

    # 计算均线
    mas = {}
    for p in cfg["ma_periods"]:
        arr = calc_ma(klines, p)
        mas[p] = arr[-1] if arr[-1] is not None else None
        if mas[p] is None:
            return None

    # 条件1: 价格突破所有均线
    all_ma_values = [mas[p] for p in cfg["ma_periods"]]
    highest_ma = max(all_ma_values)
    lowest_ma = min(all_ma_values)

    if latest_close <= highest_ma:
        return None

    # 条件2: 刚站上MA20 (7天前价格不超过MA20*1.03)
    lookback = min(7, n - 21)
    if lookback >= 5:
        ma20_lookback = calc_ma(klines[:-lookback], 20)[-1] if len(klines) > lookback else None
        if ma20_lookback is not None and ma20_lookback > 0:
            price_lookback = closes[-(lookback+1)]
            if price_lookback > ma20_lookback * 1.03:
                return None

    # 条件3: 未大涨
    price_to_highest = latest_close / highest_ma
    if price_to_highest > cfg["price_to_highest_ma_ratio_max"]:
        return None

    price_to_lowest = latest_close / lowest_ma
    if price_to_lowest < cfg["price_to_lowest_ma_ratio_min"]:
        return None

    # 检查涨幅不过激
    gains = []
    for i in range(1, min(6, n)):
        gain = (closes[-i] - closes[-(i+1)]) / closes[-(i+1)] * 100
        gains.append(gain)
    total_gain_5 = sum(gains)
    if total_gain_5 > 20:
        return None
    if gains and max(gains) > 9:
        return None

    # 条件4: 均线簇收敛
    ma120_ma250_ratio = mas[120] / mas[250] if mas[250] > 0 else 0
    if ma120_ma250_ratio > 1.30 or ma120_ma250_ratio < 0.85:
        return None

    # 条件5: 量能
    volumes = [k["volume"] for k in klines]
    vol_5 = sum(volumes[-5:]) / 5 if n >= 5 else 0
    vol_60 = sum(volumes[-60:]) / 60 if n >= 60 else vol_5
    if vol_60 > 0 and (vol_5 / vol_60) < cfg["volume_ratio_min"]:
        return None

    # 计算参考值
    ma_spread_pct = ((highest_ma - lowest_ma) / lowest_ma) * 100

    return {
        "code": code,
        "name": name,
        "price": round(latest_close, 2),
        "strategy": "ma-breakout",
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
        "change_pct": round(quote.get("change_pct", 0), 2) if quote else 0,
        "total_mv": round(quote.get("total_mv", 0), 1) if quote else 0,
        "amount": round(quote.get("amount", 0), 2) if quote else 0,
        "turnover": round(quote.get("turnover", 0), 2) if quote else 0,
    }


def output_ma_breakout(results, cfg):
    """策略2输出"""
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
    log(f"\n🎯 重点关注（刚突破+均线收敛，排名前10）：")
    for i, r in enumerate(results[:10]):
        log(
            f"  {i+1}. {r['code']} {r['name']:<7s} "
            f"价{r['price']:.2f}  突破比{r['price_to_highest_ma']:.3f}  "
            f"均线差{r['ma_spread_pct']:.1f}%  "
            f"MA120/250={r['ma120_ma250_ratio']:.3f}"
        )


# ═══════════════════════════════════════════════════════
#  策略注册表
# ═══════════════════════════════════════════════════════

STRATEGIES = {
    "bullish-3candle": {
        "meta": STRATEGY_BULLISH_3CANDLE,
        "filter": filter_bullish_3candle,
        "output": output_bullish_3candle,
    },
    "ma-breakout": {
        "meta": STRATEGY_MA_BREAKOUT,
        "filter": filter_ma_breakout,
        "output": output_ma_breakout,
    },
}

DEFAULT_STRATEGY = "bullish-3candle"


def list_strategies():
    print("可用的选股策略：")
    print("-" * 60)
    for sid, s in STRATEGIES.items():
        m = s["meta"]
        print(f"  {sid:20s}  {m['name']}")
        print(f"  {'':20s}  {m['desc']}")
        c = m["config"]
        print(f"  {'':20s}  市值 {c['market_cap_min']}~{c['market_cap_max']}亿"
              f"  价≥{c['price_min']}  额≥{c.get('amount_min', 0)}亿")
        print()


# ═══════════════════════════════════════════════════════
#  通用主流程
# ═══════════════════════════════════════════════════════

def run_strategy(strategy_id):
    """运⾏指定策略"""
    t0 = time.time()
    s = STRATEGIES[strategy_id]
    meta = s["meta"]
    cfg = meta["config"]
    filter_fn = s["filter"]
    output_fn = s["output"]

    log("=" * 65)
    log(f"📈 A股形态选股器 — '{meta['name']}'")
    log(f"   市值: {cfg['market_cap_min']}~{cfg['market_cap_max']}亿"
        f"  成交额≥{cfg.get('amount_min', 0)}亿  价格≥{cfg['price_min']}元")
    log(f"   策略: {meta['desc']}")
    log("=" * 65)

    # Step 1: 股票列表
    all_stocks = get_stock_list()
    log(f"股票池: {len(all_stocks)} 只")

    # Step 2: 批量行情 + 初筛
    log("获取批量行情数据...")
    quotes = get_batch_quotes(all_stocks)
    log(f"行情返回: {len(quotes)} 只")

    candidates = []
    amount_min = cfg.get("amount_min", 0)
    is_pre_market = datetime.now().hour < 9 or (datetime.now().hour == 9 and datetime.now().minute < 30)

    for code, name in all_stocks:
        q = quotes.get(code)
        if not q:
            continue
        mv = q.get("total_mv", 0)
        if mv < cfg.get("market_cap_min", 0) or mv > cfg.get("market_cap_max", 99999):
            continue
        if q.get("price", 0) < cfg["price_min"]:
            continue
        # 盘前成交额为0，跳过金额过滤
        if not is_pre_market and amount_min > 0:
            if q.get("amount", 0) < amount_min:
                continue
        candidates.append((code, name, q))

    log(f"初筛通过: {len(candidates)} 只")

    if len(candidates) == 0:
        log("⚠️ 无候选股票")
        log(f"\n⏱ 总耗时: {(time.time()-t0):.0f}秒")
        return

    # Step 3: 并发拉日K线
    results = []
    completed = 0
    total = len(candidates)
    max_workers = cfg.get("max_concurrent", 20)
    lookback = max(cfg.get("daily_volume_lookback", 65), cfg.get("kline_days", 65))
    log(f"获取日K线 {total} 只（并发{max_workers}）...")

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        fut_map = {ex.submit(get_daily_kline, code, lookback): (code, name, q)
                   for code, name, q in candidates}

        for fut in as_completed(fut_map):
            code, name, q = fut_map[fut]
            klines = fut.result()
            hit = filter_fn(code, name, klines, q, cfg)
            if hit:
                results.append(hit)
            completed += 1
            if completed % 200 == 0:
                elapsed = time.time() - t0
                rate = completed / elapsed if elapsed > 0 else 0
                log(f"  进度: {completed}/{total} ({rate:.0f}/s)  命中: {len(results)}")

    # 排序
    if strategy_id == "ma-breakout":
        results.sort(key=lambda x: x.get("price_to_highest_ma", 999))
    else:
        results.sort(key=lambda x: (x.get("ma5_ma60_ratio", 999)))

    log(f"✅ 筛选通过: {len(results)} 只")
    log(f"⏱ 耗时: {(time.time()-t0):.0f}秒")

    if not results:
        log("⚠️ 无符合条件股票")
        return

    # 输出
    output_fn(results, cfg)
    log("")

    # 保存结果
    out_dir = os.path.join(os.path.dirname(__file__), "pending")
    os.makedirs(out_dir, exist_ok=True)
    out_file = os.path.join(out_dir, f"selector_{strategy_id}.json")
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    log(f"结果已保存: {out_file}")

    # 简短版
    brief_file = os.path.join(out_dir, f"selector_{strategy_id}_brief.txt")
    lines = [
        f"📊 {meta['name']} 选股结果",
        f"市值{cfg['market_cap_min']}-{cfg['market_cap_max']}亿 | 价格≥{cfg['price_min']}",
        f"共 {len(results)} 只符合条件\n",
    ]
    for i, r in enumerate(results[:10]):
        if strategy_id == "ma-breakout":
            lines.append(f"{i+1}. {r['code']} {r['name']} 价{r['price']:.2f} 突破{r.get('price_to_highest_ma', 0):.2%}")
        else:
            lines.append(f"{i+1}. {r['code']} {r['name']} 价{r['price']:.2f} MA5/60={r.get('ma5_ma60_ratio', 0):.3f}")
    lines.append(f"\n详情见 {out_file}")
    with open(brief_file, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    log(f"短版已保存: {brief_file}")


# ═══════════════════════════════════════════════════════
#  入口
# ═══════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(description="A股形态选股器")
    parser.add_argument("--strategy", "-s", default=DEFAULT_STRATEGY,
                        help=f"策略ID (默认: {DEFAULT_STRATEGY})")
    parser.add_argument("--list", "-l", action="store_true", help="列出可用策略")
    args = parser.parse_args()

    if args.list:
        list_strategies()
        return

    if args.strategy not in STRATEGIES:
        print(f"❌ 未知策略: {args.strategy}")
        print(f"可用策略: {', '.join(STRATEGIES.keys())}")
        print(f"用 --list 查看详情")
        sys.exit(1)

    run_strategy(args.strategy)


if __name__ == "__main__":
    main()
