# TAKY TRADER AI V2 — Android paper engine
# Paper trading ONLY. Public Binance market data; never places real orders.
# Requirements: requests (stdlib handles XML, indicators, time, JSON).
# Keep the old file and state. V2 uses a separate state file and starts a clean $1,000 paper ledger.

import json, os, time, math
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree
import requests

TELEGRAM_BOT_TOKEN = "PUT_TELEGRAM_BOT_TOKEN_HERE"
TELEGRAM_CHAT_ID = "PUT_YOUR_CHAT_ID_HERE"

START_BALANCE = 1000.0
RISK_PCT = 0.5
DAILY_LOSS_PCT = 1.0
MAX_TRADES_PER_DAY = 9
MAX_CONSECUTIVE_LOSSES = 2
MAX_OPEN_POSITIONS = 2
MAX_TOTAL_OPEN_RISK_PCT = 1.0
MAX_NOTIONAL_PCT = 20.0
POLL_SECONDS = 8
FEE_PER_SIDE = 0.001       # conservative assumed spot fee: 0.10%
SLIPPAGE_PER_SIDE = 0.0002 # assumed slippage: 0.02%
COST_PER_SIDE = FEE_PER_SIDE + SLIPPAGE_PER_SIDE
REWARD_RISK_NET = 1.5
NEWS_BLOCK_MINUTES = 20
SYMBOLS = ["BTCUSDT", "ETHUSDT", "BNBUSDT", "XRPUSDT", "PROMUSDT", "EVAAUSDT"]
STATE_FILE = "taky_mobile_v2_state.json"
BASE = "https://api.binance.com"
NEWS_RSS = "https://www.coindesk.com/arc/outboundfeeds/rss/"
NEWS_TERMS = ("hack", "exploit", "breach", "halt", "delist", "lawsuit",
              "bankruptcy", "outage", "emergency", "attack", "liquidation cascade")

http = requests.Session()
http.headers.update({"User-Agent": "TAKY-Paper-Engine/2.0"})

def now_utc():
    return datetime.now(timezone.utc)

def utc_day():
    return now_utc().strftime("%Y-%m-%d")

def fresh_state():
    return {"balance": START_BALANCE, "equity": START_BALANCE, "paused": True,
            "day": utc_day(), "day_start": START_BALANCE, "daily_trades": 0,
            "loss_streak": 0, "positions": {}, "history": [], "last_bar": {},
            "news_checked": 0, "news_block_until": 0, "news_headline": "",
            "feed_warning": "", "started": now_utc().isoformat()}

def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                s = json.load(f)
            base = fresh_state()
            base.update(s)
            return base
        except Exception:
            pass
    return fresh_state()

state = load_state()

def save():
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    os.replace(tmp, STATE_FILE)

def tg_send(message):
    if "PUT_" in TELEGRAM_BOT_TOKEN or "PUT_" in TELEGRAM_CHAT_ID:
        print(message)
        return
    try:
        r = requests.post("https://api.telegram.org/bot" + TELEGRAM_BOT_TOKEN + "/sendMessage",
                          data={"chat_id": TELEGRAM_CHAT_ID, "text": message}, timeout=10)
        r.raise_for_status()
        if not r.json().get("ok"):
            print("Telegram API rejected sendMessage:", r.text[:250])
    except Exception as e:
        print("Telegram send error:", repr(e))

def tg_commands(offset):
    if "PUT_" in TELEGRAM_BOT_TOKEN or "PUT_" in TELEGRAM_CHAT_ID:
        return offset
    try:
        r = requests.get("https://api.telegram.org/bot" + TELEGRAM_BOT_TOKEN + "/getUpdates",
                         params={"offset": offset, "timeout": 0}, timeout=5)
        r.raise_for_status()
        data = r.json()
        for item in data.get("result", []):
            offset = max(offset, item["update_id"] + 1)
            msg = item.get("message", {})
            chat = str(msg.get("chat", {}).get("id", ""))
            if chat != str(TELEGRAM_CHAT_ID):
                continue
            words = (msg.get("text") or "").strip().lower().split()
            cmd = words[0].split("@")[0] if words else ""
            if cmd in ("/help", "/start"):
                tg_send("TAKY TRADER AI V2 — PAPER ONLY\n/status\n/balance\n/trades\n/signals\n/pause\n/resume\n\nV2 starts PAUSED. Resume only after reviewing this test build.")
            elif cmd == "/pause":
                state["paused"] = True
                save()
                tg_send("⏸️ New entries paused. Existing paper positions remain monitored.")
            elif cmd == "/resume":
                state["paused"] = False
                save()
                tg_send("▶️ Paper entries enabled. Simulation only; no real orders.")
            elif cmd == "/status":
                tg_send(status_text())
            elif cmd == "/balance":
                tg_send("Paper balance: $%.2f\nEquity incl. open P/L: $%.2f\nOpen positions: %d" %
                        (state["balance"], state["equity"], len(state["positions"])))
            elif cmd == "/trades":
                rows = state["history"][-10:]
                tg_send("Recent paper trades:\n" + ("\n".join(
                    "%s %s | %s | P/L $%.2f" % (x["symbol"], x["side"], x["reason"], x["pnl"])
                    for x in rows) if rows else "No closed trades yet."))
            elif cmd == "/signals":
                tg_send("Strategy: EMA 9/21 + RSI 14 + MACD 12/26/9 + ATR 14; volume surge; liquidity sweep/zones; order-book imbalance; taker-flow; prior-day levels; opening-session context; RSS risk-headline filter. A setup must pass multiple confirmations.")
        return offset
    except Exception as e:
        print("Telegram poll error:", repr(e))
        return offset

def status_text():
    mode = "PAUSED" if state["paused"] else "RUNNING"
    news = state.get("news_headline") or "No risk headline detected"
    return ("TAKY V2 — %s\nBalance: $%.2f\nEquity: $%.2f\n"
            "Entries today: %d/%d\nLoss streak: %d\nOpen positions: %d/%d\n"
            "Daily loss limit: %.1f%%\nNews filter: %s\n"
            "Symbols: %s" %
            (mode, state["balance"], state["equity"], state["daily_trades"],
             MAX_TRADES_PER_DAY, state["loss_streak"], len(state["positions"]),
             MAX_OPEN_POSITIONS, DAILY_LOSS_PCT, news, ", ".join(SYMBOLS)))

def get_json(path, params=None, timeout=10):
    r = http.get(BASE + path, params=params or {}, timeout=timeout)
    r.raise_for_status()
    return r.json()

def get_klines(symbol, interval="1m", limit=100):
    return get_json("/api/v3/klines", {"symbol": symbol, "interval": interval, "limit": limit})

def ema(values, period):
    if len(values) < period:
        return []
    k = 2.0 / (period + 1)
    out = sum(values[:period]) / period
    result = [None] * (period - 1) + [out]
    for v in values[period:]:
        out = v * k + out * (1-k)
        result.append(out)
    return result

def rsi(values, period=14):
    if len(values) <= period:
        return None
    changes = [values[i] - values[i-1] for i in range(1, len(values))]
    gains = [max(x, 0.0) for x in changes]
    losses = [max(-x, 0.0) for x in changes]
    ag = sum(gains[:period]) / period
    al = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        ag = (ag*(period-1) + gains[i]) / period
        al = (al*(period-1) + losses[i]) / period
    if al == 0:
        return 100.0
    return 100.0 - 100.0 / (1.0 + ag/al)

def macd(values):
    e12, e26 = ema(values, 12), ema(values, 26)
    if not e12 or not e26:
        return None, None, None
    line = [None if a is None or b is None else a-b for a, b in zip(e12, e26)]
    valid = [x for x in line if x is not None]
    sig_valid = ema(valid, 9)
    if not sig_valid:
        return None, None, None
    signal = [None] * (len(line) - len(sig_valid)) + sig_valid
    hist = [None if a is None or b is None else a-b for a, b in zip(line, signal)]
    return line[-1], signal[-1], hist[-1]

def atr(kl, period=14):
    if len(kl) < period + 1:
        return None
    trs = []
    for i in range(1, len(kl)):
        hi, lo, prev = float(kl[i][2]), float(kl[i][3]), float(kl[i-1][4])
        trs.append(max(hi-lo, abs(hi-prev), abs(lo-prev)))
    return sum(trs[-period:]) / period

def volume_ratio(kl, period=20):
    if len(kl) < period + 1:
        return 0.0
    vols = [float(x[5]) for x in kl]
    base = sum(vols[-period-1:-1]) / period
    return vols[-1] / base if base > 0 else 0.0

def candle_features(kl):
    # kl contains CLOSED candles only.
    c = kl[-1]
    op, hi, lo, cl = map(float, (c[1], c[2], c[3], c[4]))
    body = abs(cl-op)
    span = max(hi-lo, 1e-12)
    return {"open": op, "high": hi, "low": lo, "close": cl,
            "bull": cl > op, "bear": cl < op,
            "lower_wick": min(op, cl)-lo, "upper_wick": hi-max(op, cl),
            "body_ratio": body/span}

def orderbook_metrics(symbol):
    book = get_json("/api/v3/depth", {"symbol": symbol, "limit": 100})
    bids, asks = book.get("bids", [])[:20], book.get("asks", [])[:20]
    bid_value = sum(float(p)*float(q) for p, q in bids)
    ask_value = sum(float(p)*float(q) for p, q in asks)
    total = bid_value + ask_value
    imbalance = (bid_value-ask_value)/total if total else 0.0
    bid_sizes = [float(p)*float(q) for p, q in bids]
    ask_sizes = [float(p)*float(q) for p, q in asks]
    notionals = bid_sizes + ask_sizes
    med = sorted(notionals)[len(notionals)//2] if notionals else 0.0
    largest_bid = max(bid_sizes) if bid_sizes else 0.0
    largest_ask = max(ask_sizes) if ask_sizes else 0.0
    largest = max(largest_bid, largest_ask)
    wall_ratio = largest/med if med > 0 else 0.0
    return {"imbalance": imbalance, "bid_value": bid_value,
            "ask_value": ask_value, "wall_ratio": wall_ratio,
            "bid_wall_ratio": largest_bid/med if med > 0 else 0.0,
            "ask_wall_ratio": largest_ask/med if med > 0 else 0.0}

def taker_flow_30s(symbol):
    start_ms = int((time.time()-30)*1000)
    trades = get_json("/api/v3/aggTrades", {"symbol": symbol, "startTime": start_ms, "limit": 1000})
    buy = sell = 0.0
    for t in trades:
        value = float(t["p"])*float(t["q"])
        if t.get("m"):
            sell += value
        else:
            buy += value
    total = buy+sell
    return (buy-sell)/total if total else 0.0

def two_minute_trend(kl, side):
    # Aggregate completed 1m candles into completed 2m closes (Binance spot has no native 2m kline).
    groups = {}
    for row in kl[:-1]:
        bucket = int(row[0]) // 120000
        groups.setdefault(bucket, []).append((int(row[0]), float(row[4])))
    # Only use fully formed 2m candles containing both 1m bars.
    closes = [sorted(rows)[-1][1] for k, rows in sorted(groups.items()) if len(rows) >= 2]
    if len(closes) < 25:
        return False
    a, b = ema(closes, 9), ema(closes, 21)
    return a[-1] > b[-1] if side == "BUY" else a[-1] < b[-1]

def taker_flow(symbol):
    trades = get_json("/api/v3/aggTrades", {"symbol": symbol, "limit": 300})
    buy = sell = 0.0
    for t in trades:
        value = float(t["p"])*float(t["q"])
        if t.get("m"):
            sell += value  # buyer was maker => sell-initiated trade
        else:
            buy += value
    total = buy + sell
    return (buy-sell)/total if total else 0.0

def previous_day_levels(symbol):
    daily = get_klines(symbol, "1d", 3)
    if len(daily) < 2:
        return None, None
    prev = daily[-2]
    return float(prev[2]), float(prev[3])

def liquidity_context(kl, prev_high, prev_low):
    # Last candle is the current closed candle; compare against the preceding 20 bars.
    f = candle_features(kl)
    prior = kl[-21:-1]
    prior_high = max(float(x[2]) for x in prior)
    prior_low = min(float(x[3]) for x in prior)
    tolerance = f["close"] * 0.0005
    equal_highs = sum(1 for x in prior if abs(float(x[2])-prior_high) <= tolerance) >= 2
    equal_lows = sum(1 for x in prior if abs(float(x[3])-prior_low) <= tolerance) >= 2
    sweep_low = f["low"] < prior_low and f["close"] > prior_low and f["bull"]
    sweep_high = f["high"] > prior_high and f["close"] < prior_high and f["bear"]
    near_prev_low = prev_low is not None and abs(f["low"]-prev_low) <= max(tolerance, f["close"]*0.001)
    near_prev_high = prev_high is not None and abs(f["high"]-prev_high) <= max(tolerance, f["close"]*0.001)
    return {"sweep_buy": sweep_low, "sweep_sell": sweep_high,
            "prior_high": prior_high, "prior_low": prior_low,
            "equal_highs": equal_highs, "equal_lows": equal_lows,
            "near_prev_high": near_prev_high, "near_prev_low": near_prev_low}

def opening_context():
    # Use timezone-aware DST rules when the device has its timezone database.
    now = now_utc()
    try:
        from zoneinfo import ZoneInfo
        london = now.astimezone(ZoneInfo("Europe/London"))
        new_york = now.astimezone(ZoneInfo("America/New_York"))
        london_open = london.hour == 8 and london.minute < 15
        ny_open = new_york.hour == 9 and 30 <= new_york.minute < 45
        return london_open or ny_open, ("London" if london_open else "New York" if ny_open else "none")
    except Exception:
        return False, "timezone data unavailable"

def funding_context(symbol):
    # Public perpetual-futures funding data is context only; this bot still paper-trades spot prices.
    try:
        r = requests.get("https://fapi.binance.com/fapi/v1/premiumIndex",
                         params={"symbol": symbol}, timeout=6)
        r.raise_for_status()
        item = r.json()
        minutes = (int(item["nextFundingTime"])/1000.0-time.time())/60.0
        return float(item["lastFundingRate"]), minutes
    except Exception:
        return None, None

def timeframe_agrees(symbol, interval, side):
    try:
        bars = get_klines(symbol, interval, 80)[:-1]
        closes = [float(x[4]) for x in bars]
        a, b = ema(closes, 9), ema(closes, 21)
        if not a or not b:
            return False
        return a[-1] > b[-1] if side == "BUY" else a[-1] < b[-1]
    except Exception:
        return False

def refresh_news():
    ts = time.time()
    if ts - state.get("news_checked", 0) < 300:
        return
    state["news_checked"] = ts
    try:
        r = requests.get(NEWS_RSS, timeout=8, headers={"User-Agent": "TAKY-Paper-Engine/2.0"})
        r.raise_for_status()
        root = ElementTree.fromstring(r.content)
        headlines = []
        for item in root.findall(".//item")[:30]:
            title = item.findtext("title") or ""
            pub = item.findtext("pubDate") or ""
            try:
                published = parsedate_to_datetime(pub)
                if published.tzinfo is None:
                    published = published.replace(tzinfo=timezone.utc)
                age_minutes = (now_utc()-published.astimezone(timezone.utc)).total_seconds()/60.0
            except Exception:
                age_minutes = 99999
            if 0 <= age_minutes <= NEWS_BLOCK_MINUTES:
                headlines.append(title)
        flagged = [title for title in headlines if any(term in title.lower() for term in NEWS_TERMS)]
        if flagged:
            state["news_block_until"] = ts + NEWS_BLOCK_MINUTES*60
            state["news_headline"] = flagged[0][:180]
        elif ts >= state.get("news_block_until", 0):
            state["news_headline"] = "No matching risk headline in RSS feed"
        state["feed_warning"] = ""
    except Exception as e:
        state["feed_warning"] = "RSS unavailable: " + str(e)[:100]
    save()

def news_blocked():
    return time.time() < state.get("news_block_until", 0)

def estimate_open_equity(mark_prices):
    total = state["balance"]
    for symbol, p in state["positions"].items():
        mark = mark_prices.get(symbol, p["entry"])
        direction = 1 if p["side"] == "BUY" else -1
        gross = (mark-p["entry"])*p["qty"]*direction
        costs = (p["entry"]+mark)*p["qty"]*COST_PER_SIDE
        total += gross-costs
    state["equity"] = total
    return total

def position_risk(p):
    # Risk includes stop distance plus estimated entry/exit fees and slippage.
    return p["qty"] * (abs(p["entry"]-p["sl"]) +
                       (p["entry"]+p["sl"])*COST_PER_SIDE)

def close_position(symbol, price, reason):
    p = state["positions"].pop(symbol, None)
    if not p:
        return
    direction = 1 if p["side"] == "BUY" else -1
    gross = (price-p["entry"])*p["qty"]*direction
    costs = (p["entry"]+price)*p["qty"]*COST_PER_SIDE
    pnl = gross-costs
    state["balance"] += pnl
    if pnl < 0:
        state["loss_streak"] += 1
    else:
        state["loss_streak"] = 0
    if state["loss_streak"] >= MAX_CONSECUTIVE_LOSSES:
        state["paused"] = True
        tg_send("🛑 Two consecutive net losses. New entries automatically paused.")
    state["history"].append({"symbol": symbol, "side": p["side"], "entry": p["entry"],
        "exit": price, "qty": p["qty"], "pnl": pnl, "gross": gross, "costs": costs,
        "reason": reason, "time": now_utc().isoformat()})
    state["history"] = state["history"][-500:]
    state["equity"] = state["balance"]
    tg_send("📕 V2 PAPER CLOSE %s %s\nReason: %s\nGross: $%.2f | Costs: $%.2f\nNet P/L: $%.2f\nBalance: $%.2f" %
            (symbol, p["side"], reason, gross, costs, pnl, state["balance"]))
    save()

def manage_position(symbol, candle, bar_id):
    p = state["positions"].get(symbol)
    if not p or bar_id == p.get("entry_bar"):
        return
    if bar_id == p.get("last_managed_bar"):
        return
    p["last_managed_bar"] = bar_id
    op, hi, lo = float(candle[1]), float(candle[2]), float(candle[3])
    if p["side"] == "BUY":
        if op <= p["sl"]:
            close_position(symbol, op, "STOP_GAP")
        elif lo <= p["sl"] and hi >= p["tp"]:
            close_position(symbol, p["sl"], "STOP_BOTH_TOUCHED")
        elif lo <= p["sl"]:
            close_position(symbol, p["sl"], "STOP")
        elif op >= p["tp"] or hi >= p["tp"]:
            close_position(symbol, p["tp"], "TARGET")
    else:
        if op >= p["sl"]:
            close_position(symbol, op, "STOP_GAP")
        elif hi >= p["sl"] and lo <= p["tp"]:
            close_position(symbol, p["sl"], "STOP_BOTH_TOUCHED")
        elif hi >= p["sl"]:
            close_position(symbol, p["sl"], "STOP")
        elif op <= p["tp"] or lo <= p["tp"]:
            close_position(symbol, p["tp"], "TARGET")
    save()

def analyze_symbol(symbol, kl):
    # Closed candles only; exclude the still-forming final candle.
    closed = kl[:-1]
    if len(closed) < 60:
        return None
    closes = [float(x[4]) for x in closed]
    e9, e21 = ema(closes, 9), ema(closes, 21)
    rv = rsi(closes, 14)
    ml, ms, mh = macd(closes)
    av = atr(closed, 14)
    vr = volume_ratio(closed, 20)
    if not all(x is not None for x in (e9[-1], e21[-1], rv, ml, ms, mh, av)):
        return None
    ph, pl = previous_day_levels(symbol)
    liq = liquidity_context(closed, ph, pl)
    book = orderbook_metrics(symbol)
    flow = taker_flow(symbol)
    flow30 = taker_flow_30s(symbol)
    f = candle_features(closed)
    opening, session = opening_context()

    side = None
    setup = None
    score = 0
    # Reversal after a confirmed liquidity sweep.
    if liq["sweep_low"] and vr >= 1.3 and f["lower_wick"] > f["body_ratio"]*max(f["high"]-f["low"], 1e-12):
        side, setup = "BUY", "LIQUIDITY_SWEEP_REVERSAL"
    elif liq["sweep_high"] and vr >= 1.3 and f["upper_wick"] > f["body_ratio"]*max(f["high"]-f["low"], 1e-12):
        side, setup = "SELL", "LIQUIDITY_SWEEP_REVERSAL"
    # Momentum continuation if no sweep reversal is present.
    elif e9[-1] > e21[-1] and mh > 0 and rv >= 53 and f["bull"] and vr >= 1.5:
        side, setup = "BUY", "MOMENTUM_CONTINUATION"
    elif e9[-1] < e21[-1] and mh < 0 and rv <= 47 and f["bear"] and vr >= 1.5:
        side, setup = "SELL", "MOMENTUM_CONTINUATION"
    if not side:
        return None

    # Confirmation score: trend/momentum, volume, order book, taker flow, liquidity zone.
    if side == "BUY":
        score += int(e9[-1] > e21[-1]) + int(mh > 0) + int(rv >= 50)
        score += int(book["imbalance"] >= 0.08) + int(flow >= 0.05)
        score += int(liq["equal_lows"] or liq["near_prev_low"])
    else:
        score += int(e9[-1] < e21[-1]) + int(mh < 0) + int(rv <= 50)
        score += int(book["imbalance"] <= -0.08) + int(flow <= -0.05)
        score += int(liq["equal_highs"] or liq["near_prev_high"])
    wall_support = (side == "BUY" and book["bid_wall_ratio"] >= 5.0) or (side == "SELL" and book["ask_wall_ratio"] >= 5.0)
    score += int(wall_support)
    if vr >= 1.5:
        score += 1
    if opening:
        score += 1
    # Multi-timeframe EMA trend confirmation (5m and 15m).
    agree_5m = timeframe_agrees(symbol, "5m", side)
    agree_15m = timeframe_agrees(symbol, "15m", side)
    agree_2m = two_minute_trend(kl, side)
    score += int(agree_5m) + int(agree_15m) + int(agree_2m)
    if side == "BUY":
        score += int(flow30 >= 0.05)
    else:
        score += int(flow30 <= -0.05)
    funding_rate, funding_minutes = funding_context(symbol)
    # Avoid fresh entries within 3 minutes of a perpetual funding event; do not infer funding from spot.
    if funding_minutes is not None and abs(funding_minutes) <= 3:
        return None
    if score < 7 or not (agree_5m and agree_15m):
        return None
    if side == "BUY" and (book["imbalance"] < -0.05 or flow < -0.10):
        return None
    if side == "SELL" and (book["imbalance"] > 0.05 or flow > 0.10):
        return None
    return {"side": side, "setup": setup, "score": score, "atr": av,
            "volume_ratio": vr, "rsi": rv, "macd_hist": mh,
            "book_imbalance": book["imbalance"], "wall_ratio": book["wall_ratio"],
            "taker_flow": flow, "taker_flow_30s": flow30, "session": session, "liq": liq,
            "funding_rate": funding_rate, "funding_minutes": funding_minutes,
            "agree_2m": agree_2m, "agree_5m": agree_5m, "agree_15m": agree_15m,
            "signal_bar": str(closed[-1][0])}

def maybe_open(symbol, kl):
    if state["paused"] or news_blocked() or symbol in state["positions"]:
        return
    if state["daily_trades"] >= MAX_TRADES_PER_DAY or state["loss_streak"] >= MAX_CONSECUTIVE_LOSSES:
        return
    if len(state["positions"]) >= MAX_OPEN_POSITIONS:
        return
    if state["equity"] <= state["day_start"]*(1-DAILY_LOSS_PCT/100):
        state["paused"] = True
        tg_send("🛑 Daily equity loss limit reached. Entries paused.")
        save()
        return
    analysis = analyze_symbol(symbol, kl)
    if not analysis:
        return
    # Use current ticker price after the signal candle has closed; do not enter at a past candle close.
    ticker = get_json("/api/v3/ticker/price", {"symbol": symbol})
    entry = float(ticker["price"])
    distance = analysis["atr"]*1.5
    if distance <= 0 or not math.isfinite(distance):
        return
    side = analysis["side"]
    sl = entry-distance if side == "BUY" else entry+distance

    # Solve target distance so estimated net reward/risk remains >= configured ratio after costs.
    risk_per_unit = distance + (entry+sl)*COST_PER_SIDE
    target_distance = (REWARD_RISK_NET*risk_per_unit + 2*entry*COST_PER_SIDE)/(1-COST_PER_SIDE)
    tp = entry+target_distance if side == "BUY" else entry-target_distance
    risk_cash = state["equity"]*RISK_PCT/100
    qty = risk_cash/risk_per_unit

    # Cap notional exposure to avoid enormous positions when ATR is unusually small.
    max_notional = state["equity"]*MAX_NOTIONAL_PCT/100
    qty = min(qty, max_notional/entry)
    if qty <= 0 or qty*entry < 5:
        return
    new_position = {"side": side, "entry": entry, "sl": sl, "tp": tp, "qty": qty,
                    "entry_bar": analysis["signal_bar"], "last_managed_bar": analysis["signal_bar"],
                    "setup": analysis["setup"], "score": analysis["score"],
                    "risk_cash": qty*risk_per_unit}
    current_risk = sum(position_risk(p) for p in state["positions"].values())
    if current_risk + new_position["risk_cash"] > state["equity"]*MAX_TOTAL_OPEN_RISK_PCT/100:
        return

    state["positions"][symbol] = new_position
    state["daily_trades"] += 1
    tg_send("🟢 V2 PAPER OPEN %s %s\\nSetup: %s | Score: %d/13\\nEntry: %.8g\\nSL: %.8g\\nTP: %.8g\\nEstimated max risk incl. costs: $%.2f\\nRSI: %.1f | Volume: %.2fx\\nBook imbalance: %.3f | Taker flow: %.3f | 30s flow: %.3f\\n2m/5m/15m trend confirmed\\nFunding rate: %s | Next funding: %s min\\nSession: %s\\nSimulation only." %
        (symbol, side, analysis["setup"], analysis["score"], entry, sl, tp,
         new_position["risk_cash"], analysis["rsi"], analysis["volume_ratio"],
         analysis["book_imbalance"], analysis["taker_flow"], analysis["taker_flow_30s"],
         str(analysis["funding_rate"]),
         str(round(analysis["funding_minutes"], 1)) if analysis["funding_minutes"] is not None else "n/a",
         analysis["session"]))
    save()

def reset_day():
    today = utc_day()
    if state["day"] != today:
        state["day"] = today
        state["day_start"] = state["equity"]
        state["daily_trades"] = 0
        state["loss_streak"] = 0
        save()

def main():
    offset = 0
    # Start paused intentionally; old Telegram commands are not replayed on restart.
    try:
        old = requests.get("https://api.telegram.org/bot" + TELEGRAM_BOT_TOKEN + "/getUpdates",
                           params={"offset": -1, "timeout": 0}, timeout=5).json() if "PUT_" not in TELEGRAM_BOT_TOKEN else {}
        if old.get("result"):
            offset = old["result"][-1]["update_id"] + 1
    except Exception:
        pass
    tg_send("🤖 TAKY TRADER AI V2 started in PAUSED mode. Send /help. Paper only; no real orders.")
    try:
        info = get_json("/api/v3/exchangeInfo", timeout=12)
        supported = {x["symbol"] for x in info.get("symbols", []) if x.get("status") == "TRADING"}
    except Exception as e:
        supported = set()
        tg_send("Public symbol list error: " + str(e)[:150])
    active = [s for s in SYMBOLS if s in supported]
    missing = [s for s in SYMBOLS if s not in supported]
    tg_send("Available public-data pairs: " + (", ".join(active) if active else "none") +
            "\nUnavailable: " + (", ".join(missing) if missing else "none") +
            "\nPublic data only; no exchange account or real orders.")
    if not active:
        tg_send("No symbols available; engine stays idle.")
    while True:
        mark_prices = {}
        market = {}
        try:
            reset_day()
            refresh_news()
            offset = tg_commands(offset)

            # Pass 1: fetch all symbols and calculate portfolio equity before new entries.
            for symbol in active:
                try:
                    kl = get_klines(symbol, "1m", 100)
                    if len(kl) < 3:
                        continue
                    bar_id = str(kl[-2][0])
                    mark_prices[symbol] = float(kl[-1][4])
                    market[symbol] = (kl, bar_id)
                except Exception as e:
                    print("Market data error", symbol, repr(e))

            estimate_open_equity(mark_prices)

            # Pass 2: manage existing positions only on a fresh fully closed candle.
            fresh = []
            for symbol, pair in market.items():
                kl, bar_id = pair
                if state["last_bar"].get(symbol) != bar_id:
                    state["last_bar"][symbol] = bar_id
                    manage_position(symbol, kl[-2], bar_id)
                    fresh.append((symbol, kl))

            # Recalculate equity after closes; apply daily stop before new entries.
            estimate_open_equity(mark_prices)
            if state["equity"] <= state["day_start"]*(1-DAILY_LOSS_PCT/100):
                if not state["paused"]:
                    state["paused"] = True
                    tg_send("🛑 Daily equity loss limit reached (realized + floating). New entries paused.")

            if not state["paused"] and not news_blocked():
                for symbol, kl in fresh:
                    maybe_open(symbol, kl)

            estimate_open_equity(mark_prices)
            save()
        except KeyboardInterrupt:
            tg_send("TAKY V2 stopped by user.")
            break
        except Exception as e:
            print("Main loop error:", repr(e))
        time.sleep(POLL_SECONDS)

if __name__ == "__main__":
    main()
