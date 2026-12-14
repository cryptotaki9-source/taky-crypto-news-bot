# TAKY TRADER AI — Paper test (MT5)

This first experiment is a **Strategy Tester-only** Expert Advisor. It has a hard runtime gate that refuses to initialize on a normal live/demo chart. Orders are generated only inside the MT5 Strategy Tester, where they are simulated.

## Assets
The intended watchlist from the earlier project is BTC, ETH, BNB, XRP, PROM and EVAA. The exact MT5 contract names are broker-dependent (for example, a broker may use suffixes such as `.m` or `.pro`). This EA runs on one chart symbol at a time; test each asset only if it exists in the broker's Market Watch.

## Strategy (initial research baseline, not a proven edge)
- M1 signal timeframe by default.
- EMA 9/21 crossover on closed candles.
- RSI 14 confirmation (>=52 for buys, <=48 for sells).
- ATR 14 stop distance multiplied by 1.5.
- Take-profit at 1.5R.
- Risk target: 0.5% of tester equity per trade.
- Daily equity loss guard: 1%.
- Maximum 9 entries per day per tested symbol.
- Pause after 2 consecutive losing exits until the next tester day.

These are test parameters, not a claim of profitability. Spread, commission, swaps, execution assumptions and available history materially affect results. Run every symbol separately and include realistic costs.

## Install and test
1. Download `taky_paper_ea.mq5` from this repository.
2. In MT5 desktop, open **File → Open Data Folder → MQL5 → Experts**.
3. Copy the file into `MQL5/Experts`.
4. Open MetaEditor and compile the file.
5. In MT5, open **View → Strategy Tester**.
6. Select `TAKY_TRADER_AI_PAPER`, choose one available crypto symbol, select **Every tick based on real ticks** where available, and set timeframe to M1.
7. Run a historical test. Review the Results, Graph and Report tabs.

## Important limitations
- This is not connected to Telegram yet.
- It does not connect to or place orders through Binance.
- It does not run continuously on GitHub Actions.
- The current code is deliberately blocked outside Strategy Tester. Do not remove that safety gate for live trading.
- The EA is a first baseline for research, not a validated scalping strategy. Test a sufficiently large sample and compare out-of-sample periods before considering any live use.
- The MT5 broker may not offer all six crypto instruments. Confirm exact symbols and contract specifications before testing.
