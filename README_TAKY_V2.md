# TAKY TRADER AI V2 — Android paper simulation

## Safety
- Simulation only. No real orders, no exchange-account login, and no Binance API key.
- V2 uses public Binance spot prices/order book/trade flow and public Binance perpetual funding metadata as context only.
- It starts PAUSED. Send /resume in Telegram only after you have reviewed the test setup.
- V2 uses a separate state file: taky_mobile_v2_state.json. It starts a fresh $1,000 paper ledger; the old V1 state/history is not modified.

## Install
1. In Pydroid 3, install only `requests` (Pip > requests > Install).
2. Download `taky_mobile_paper_v2.py` from this repository and open it in Pydroid.
3. Copy the existing TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID values locally from your old file into the matching two lines in V2. Never send these values to anyone.
4. Save and run V2. It will report that it is PAUSED.
5. Send /status in Telegram. When ready to test, send /resume. Use /pause to stop new entries.

## Controls
- /help
- /status
- /balance
- /trades
- /signals
- /pause
- /resume

## Risk and logic
- Target risk per trade: 0.5%, including estimated fees and slippage in sizing.
- Daily equity loss stop: 1%; pauses new entries.
- Stops after 2 consecutive net losing trades.
- Maximum 9 entries/day, 2 simultaneous positions, and 1% total open risk.
- Position notional capped at 20% of paper equity.
- Estimated fee 0.10% and slippage 0.02% per side; these are assumptions, not actual broker fees/fills.
- Signals combine EMA 9/21, RSI 14, MACD 12/26/9, ATR 14, volume expansion, liquidity sweeps, equal highs/lows, prior-day high/low, order-book imbalance and large walls, taker buy/sell flow (including a 30-second window), aggregated 2-minute trend, 5-minute and 15-minute trend confirmation, London/New York session context, and a CoinDesk RSS risk-headline filter.
- Public perpetual funding rate is checked as context; new entries are avoided within 3 minutes of a reported funding event. This is not a spot funding payment.
- A stop is assumed first if both stop and target are touched in the same 1-minute candle. New positions are not managed against the signal candle that preceded entry.

## Important limitations
- This is a research prototype, not a proven profitable strategy.
- It does not include a full economic calendar, paid news terminal, true exchange execution, queue position, or guaranteed 30-second historical candles. The 30-second signal is recent public trade-flow, not a complete 30-second candle backtest.
- Large order-book walls are a snapshot and can be spoofed or disappear; they are not proof of real support/resistance.
- The market-open context is a timing feature, not evidence that the first seconds after an opening are profitable.
- Android may stop Pydroid in the background; it is not guaranteed 24/7.
