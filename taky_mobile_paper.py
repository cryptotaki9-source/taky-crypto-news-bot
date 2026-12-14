# TAKY TRADER AI — Android paper-trading engine
# Paper simulation only. Uses public market data; never places real orders.
# Install in Pydroid 3: pip install requests
# Fill TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID below, then run this file.

import json, os, time
from datetime import datetime, timezone
import requests

TELEGRAM_BOT_TOKEN = "PUT_TELEGRAM_BOT_TOKEN_HERE"
TELEGRAM_CHAT_ID = "PUT_YOUR_CHAT_ID_HERE"
START_BALANCE = 1000.0
RISK_PCT = 0.5
DAILY_LOSS_PCT = 1.0
MAX_TRADES_PER_DAY = 9
MAX_CONSECUTIVE_LOSSES = 2
POLL_SECONDS = 8
SYMBOLS = ["BTCUSDT", "ETHUSDT", "BNBUSDT", "XRPUSDT", "PROMUSDT", "EVAAUSDT"]
STATE_FILE = "taky_mobile_state.json"
BASE = "https://api.binance.com"

http = requests.Session()
http.headers.update({"User-Agent": "TAKY-Paper-Engine/1.0"})

def utc_day():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")

def fresh_state():
    return {"balance": START_BALANCE, "equity": START_BALANCE, "paused": False,
            "day": utc_day(), "day_start": START_BALANCE, "daily_trades": 0,
            "loss_streak": 0, "positions": {}, "history": [], "last_bar": {}}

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
        requests.post(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                      data={"chat_id": TELEGRAM_CHAT_ID, "text": message},
                      timeout=10)
    except Exception as e:
        print("Telegram send error:", e)

def tg_commands(offset):
    if "PUT_" in TELEGRAM_BOT_TOKEN or "PUT_" in TELEGRAM_CHAT_ID:
        return offset
    try:
        r = requests.get(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getUpdates",
                         params={"offset": offset, "timeout": 0}, timeout=5)
        data = r.json()
        for item in data.get("result", []):
            offset = max(offset, item["update_id"] + 1)
            msg = item.get("message", {})
            chat = str(msg.get("chat", {}).get("id", ""))
            if chat != str(TELEGRAM_CHAT_ID):
                continue
            cmd = msg.get("text", "").strip().lower().split()[0] if msg.get("text") else ""
            if cmd in ("/help", "/start"):
                tg_send("TAKY MOBILE PAPER BOT\n/status — status\n/balance — balance\n/trades — recent trades\n/pause — pause entries\n/resume — resume\n\nPaper simulation only; no real orders.")
            elif cmd == "/pause":
                state["paused"] = True; save(); tg_send("⏸️ New entries paused. Open paper positions are still monitored.")
            elif cmd == "/resume":
                state["paused"] = False; save(); tg_send("▶️ Paper engine resumed.")
            elif cmd == "/status":
                tg_send(status_text())
            elif cmd == "/balance":
                tg_send(f"Paper balance: ${state['balance']:.2f}\nEquity: ${state['equity']:.2f}\nOpen positions: {len(state['positions'])}")
            elif cmd == "/trades":
                rows = state["history"][-8:]
                tg_send("Recent paper trades:\n" + ("\n".join(
                    f"{x['symbol']} {x['side']} P/L ${x['pnl']:.2f}" for x in rows) if rows else "No closed trades yet."))
        return offset
    except Exception as e:
        print("Telegram poll error:", e)
        return offset

def status_text():
    mode = "PAUSED" if state["paused"] else "RUNNING"
    return (f"TAKY MOBILE PAPER — {mode}\nBalance: ${state['balance']:.2f}\n"
            f"Equity: ${state['equity']:.2f}\nToday's entries: {state['daily_trades']}/{MAX_TRADES_PER_DAY}\n"
            f"Loss streak: {state['loss_streak']}\nOpen positions: {len(state['positions'])}\n"
            f"Symbols enabled: {', '.join(SYMBOLS)}")

def get_klines(symbol):
    r = http.get(BASE + "/api/v3/klines",
                 params={"symbol": symbol, "interval": "1m", "limit": 100}, timeout=10)
    r.raise_for_status()
    return r.json()

def ema(values, period):
    k = 2.0 / (period + 1)
    out = values[0]
    result = [out]
    for v in values[1:]:
        out = v * k + out * (1-k)
        result.append(out)
    return result

def rsi(values, period=14):
    gains, losses = [], []
    for i in range(1, len(values)):
        d = values[i] - values[i-1]
        gains.append(max(d, 0)); losses.append(max(-d, 0))
    ag = sum(gains[:period]) / period
    al = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        ag = (ag*(period-1) + gains[i]) / period
        al = (al*(period-1) + losses[i]) / period
    if al == 0: return 100.0
    return 100 - 100/(1 + ag/al)

def atr(kl, period=14):
    trs = []
    for i in range(1, len(kl)):
        high, low, prev = float(kl[i][2]), float(kl[i][3]), float(kl[i-1][4])
        trs.append(max(high-low, abs(high-prev), abs(low-prev)))
    return sum(trs[-period:]) / min(period, len(trs))

def close_position(symbol, price, reason):
    p = state["positions"].pop(symbol, None)
    if not p: return
    direction = 1 if p["side"] == "BUY" else -1
    gross = (price - p["entry"]) * p["qty"] * direction
    fees = (p["entry"] + price) * p["qty"] * 0.001
    slip = (p["entry"] + price) * p["qty"] * 0.0002
    pnl = gross - fees - slip
    state["balance"] += pnl
    state["equity"] = state["balance"]
    if pnl < 0: state["loss_streak"] += 1
    else: state["loss_streak"] = 0
    state["history"].append({"symbol": symbol, "side": p["side"], "entry": p["entry"],
                             "exit": price, "pnl": pnl, "reason": reason,
                             "time": datetime.now(timezone.utc).isoformat()})
    tg_send(f"📕 PAPER CLOSE {symbol} {p['side']}\nReason: {reason}\nP/L after estimated costs: ${pnl:.2f}\nBalance: ${state['balance']:.2f}")
    save()

def manage_position(symbol, candle):
    p = state["positions"].get(symbol)
    if not p: return
    hi, lo = float(candle[2]), float(candle[3])
    # Conservative assumption: if stop and target both touched in one candle, stop is hit first.
    if p["side"] == "BUY":
        if lo <= p["sl"]: close_position(symbol, p["sl"], "STOP")
        elif hi >= p["tp"]: close_position(symbol, p["tp"], "TARGET")
    else:
        if hi >= p["sl"]: close_position(symbol, p["sl"], "STOP")
        elif lo <= p["tp"]: close_position(symbol, p["tp"], "TARGET")

def maybe_open(symbol, kl):
    if state["paused"] or symbol in state["positions"]: return
    if state["daily_trades"] >= MAX_TRADES_PER_DAY or state["loss_streak"] >= MAX_CONSECUTIVE_LOSSES: return
    if state["equity"] <= state["day_start"] * (1 - DAILY_LOSS_PCT/100): return
    closes = [float(x[4]) for x in kl[:-1]]  # closed candles only
    if len(closes) < 40: return
    fast, slow = ema(closes, 9), ema(closes, 21)
    rv = rsi(closes)
    if len(fast) < 2: return
    side = None
    if fast[-2] <= slow[-2] and fast[-1] > slow[-1] and rv >= 52: side = "BUY"
    if fast[-2] >= slow[-2] and fast[-1] < slow[-1] and rv <= 48: side = "SELL"
    if not side: return
    a = atr(kl[:-1])
    entry = closes[-1]
    distance = a * 1.5
    if distance <= 0: return
    risk_cash = state["equity"] * RISK_PCT / 100
    qty = risk_cash / distance
    if side == "BUY": sl, tp = entry-distance, entry+distance*1.5
    else: sl, tp = entry+distance, entry-distance*1.5
    state["positions"][symbol] = {"side": side, "entry": entry, "sl": sl, "tp": tp, "qty": qty}
    state["daily_trades"] += 1
    tg_send(f"🟢 PAPER OPEN {symbol} {side}\nEntry: {entry:.8g}\nSL: {sl:.8g}\nTP: {tp:.8g}\nRisk target: {RISK_PCT}% (simulation)")
    save()

def reset_day():
    today = utc_day()
    if state["day"] != today:
        state["day"] = today
        state["day_start"] = state["balance"]
        state["daily_trades"] = 0
        state["loss_streak"] = 0
        save()

def main():
    offset = 0
    tg_send("🤖 TAKY MOBILE PAPER ENGINE started. Simulation only; no real orders. Send /help.")
    supported = set()
    try:
        info = http.get(BASE + "/api/v3/exchangeInfo", timeout=12).json()
        supported = {x["symbol"] for x in info.get("symbols", []) if x.get("status") == "TRADING"}
    except Exception as e:
        tg_send("Could not load public symbol list: " + str(e))
    active = [s for s in SYMBOLS if s in supported]
    missing = [s for s in SYMBOLS if s not in supported]
    tg_send("Available public-data pairs: " + (", ".join(active) if active else "none") +
            "\nUnavailable here: " + (", ".join(missing) if missing else "none") +
            "\nThis is only a public price feed, not a Binance account connection.")
    if not active:
        tg_send("No requested pairs available from this public feed. Engine will stay idle.")
    while True:
        try:
            reset_day()
            offset = tg_commands(offset)
            for symbol in active:
                kl = get_klines(symbol)
                # Manage using most recently closed candle.
                manage_position(symbol, kl[-2])
                bar_id = str(kl[-2][0])
                if state["last_bar"].get(symbol) != bar_id:
                    state["last_bar"][symbol] = bar_id
                    maybe_open(symbol, kl)
            state["equity"] = state["balance"]
            save()
        except KeyboardInterrupt:
            tg_send("TAKY engine stopped by user.")
            break
        except Exception as e:
            print("Loop error:", repr(e))
        time.sleep(POLL_SECONDS)

if __name__ == "__main__":
    main()
