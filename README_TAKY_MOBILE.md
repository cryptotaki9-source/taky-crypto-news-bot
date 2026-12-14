# TAKY TRADER AI — Android paper engine

## What this is
A phone-first paper-trading simulator for Pydroid 3. It reads public 1-minute crypto candles and simulates entries/exits. It does **not** connect to an MT5 account, Binance account, or place real orders. The public Binance market-data endpoint is only a free data source; no account or API key is used.

## Install on Android
1. Install Pydroid 3.
2. In its Pip section, install `requests`.
3. Download `taky_mobile_paper.py` from this repository and open it in Pydroid.
4. Create a Telegram bot with BotFather and obtain your chat ID. Never share the token in chat.
5. Put the token and chat ID in the two constants at the top of the file, on your phone only.
6. Run the script and send `/help` to the bot.

## Telegram commands
- `/status`, `/balance`, `/trades`
- `/pause` pauses new entries; existing simulated positions continue to be monitored.
- `/resume` resumes paper entries.

## Test rules
- 1-minute closed candles; EMA 9/21 crossover with RSI confirmation.
- ATR-based stop (1.5 ATR), target 1.5R.
- Risk target 0.5% per simulated trade; daily stop 1%; stop after 2 consecutive losing trades; max 9 entries per UTC day.
- Estimated round-trip fees and slippage are deducted from simulated P/L.
- If stop and target are both touched in one candle, the simulator assumes the stop was hit first.
- Only symbols actually listed by the public data source are enabled. Unsupported assets are reported at startup.

## Limitations
- This is a prototype for paper testing, not a proven profitable strategy.
- It does not test MT5 broker spreads, commissions, contract sizes, swaps, or execution.
- Android may suspend Pydroid in the background. Disable battery optimization for Pydroid and keep the phone powered/network-connected; this still does not guarantee 24/7 operation.
- The bot should be tested with paper balance only. Do not convert it to real trading without extensive validation.
