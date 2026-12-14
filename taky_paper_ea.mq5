//+------------------------------------------------------------------+
//| TAKY TRADER AI - PAPER TESTER ONLY                               |
//| Trades are allowed ONLY inside the MetaTrader 5 Strategy Tester. |
//| Live/demo chart execution is deliberately blocked.               |
//+------------------------------------------------------------------+
#property strict
#property version   "1.00"
#property description "TAKY TRADER AI - tester-only paper strategy"

#include <Trade/Trade.mqh>

input ENUM_TIMEFRAMES InpTimeframe = PERIOD_M1;
input int             InpFastEMA = 9;
input int             InpSlowEMA = 21;
input int             InpRSIPeriod = 14;
input int             InpATRPeriod = 14;
input double          InpRiskPercent = 0.5;
input double          InpDailyLossLimitPercent = 1.0;
input int             InpMaxTradesPerDay = 9;
input int             InpMaxConsecutiveLosses = 2;
input double          InpStopATRMultiplier = 1.5;
input double          InpRewardRisk = 1.5;
input ulong           InpMagic = 14122026;

CTrade trade;
int hFast = INVALID_HANDLE;
int hSlow = INVALID_HANDLE;
int hRSI  = INVALID_HANDLE;
int hATR  = INVALID_HANDLE;
datetime lastBar = 0;
int dayKey = -1;
double dayStartEquity = 0.0;
int consecutiveLosses = 0;

int MakeDayKey(datetime when)
{
   MqlDateTime d;
   TimeToStruct(when, d);
   return d.year * 10000 + d.mon * 100 + d.day;
}

datetime DayStart(datetime when)
{
   MqlDateTime d;
   TimeToStruct(when, d);
   d.hour = 0; d.min = 0; d.sec = 0;
   return StructToTime(d);
}

void ResetDayIfNeeded()
{
   int key = MakeDayKey(TimeCurrent());
   if(key != dayKey)
   {
      dayKey = key;
      dayStartEquity = AccountInfoDouble(ACCOUNT_EQUITY);
      consecutiveLosses = 0;
   }
}

int TradesOpenedToday()
{
   if(!HistorySelect(DayStart(TimeCurrent()), TimeCurrent()))
      return 0;

   int count = 0;
   for(int i = 0; i < HistoryDealsTotal(); i++)
   {
      ulong deal = HistoryDealGetTicket(i);
      if(deal == 0) continue;
      if((ulong)HistoryDealGetInteger(deal, DEAL_MAGIC) != InpMagic) continue;
      if(HistoryDealGetString(deal, DEAL_SYMBOL) != _Symbol) continue;
      if((ENUM_DEAL_ENTRY)HistoryDealGetInteger(deal, DEAL_ENTRY) == DEAL_ENTRY_IN)
         count++;
   }
   return count;
}

bool HasOpenPosition()
{
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) == _Symbol &&
         (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic)
         return true;
   }
   return false;
}

double NormalizeVolume(double volume)
{
   double minVol = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double maxVol = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX);
   double step   = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   if(step <= 0.0) return 0.0;

   volume = MathFloor(volume / step) * step;
   volume = MathMin(volume, maxVol);
   if(volume < minVol) return 0.0;

   int digits = 2;
   if(step < 0.01) digits = 3;
   if(step < 0.001) digits = 4;
   return NormalizeDouble(volume, digits);
}

double CalculateVolume(double stopDistance)
{
   double equity = AccountInfoDouble(ACCOUNT_EQUITY);
   double riskMoney = equity * InpRiskPercent / 100.0;
   double tickSize = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   double tickValue = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE);
   if(stopDistance <= 0.0 || tickSize <= 0.0 || tickValue <= 0.0)
      return 0.0;

   double lossPerLot = (stopDistance / tickSize) * tickValue;
   if(lossPerLot <= 0.0) return 0.0;
   return NormalizeVolume(riskMoney / lossPerLot);
}

bool DailyRiskAllowsTrading()
{
   if(dayStartEquity <= 0.0) return false;
   double equity = AccountInfoDouble(ACCOUNT_EQUITY);
   double floorEquity = dayStartEquity *
                        (1.0 - InpDailyLossLimitPercent / 100.0);
   if(equity <= floorEquity) return false;
   if(TradesOpenedToday() >= InpMaxTradesPerDay) return false;
   if(consecutiveLosses >= InpMaxConsecutiveLosses) return false;
   return true;
}

void OnTradeTransaction(const MqlTradeTransaction &trans,
                        const MqlTradeRequest &request,
                        const MqlTradeResult &result)
{
   if(trans.type != TRADE_TRANSACTION_DEAL_ADD || trans.deal == 0)
      return;
   if(!HistoryDealSelect(trans.deal)) return;
   if((ulong)HistoryDealGetInteger(trans.deal, DEAL_MAGIC) != InpMagic)
      return;
   if(HistoryDealGetString(trans.deal, DEAL_SYMBOL) != _Symbol)
      return;

   ENUM_DEAL_ENTRY entry =
      (ENUM_DEAL_ENTRY)HistoryDealGetInteger(trans.deal, DEAL_ENTRY);
   if(entry != DEAL_ENTRY_OUT && entry != DEAL_ENTRY_OUT_BY)
      return;

   double net = HistoryDealGetDouble(trans.deal, DEAL_PROFIT)
              + HistoryDealGetDouble(trans.deal, DEAL_SWAP)
              + HistoryDealGetDouble(trans.deal, DEAL_COMMISSION);
   if(net < 0.0) consecutiveLosses++;
   else if(net > 0.0) consecutiveLosses = 0;
}

int OnInit()
{
   // Hard safety gate: this EA cannot trade on a live or demo chart.
   if(!MQLInfoInteger(MQL_TESTER))
   {
      Print("TAKY PAPER EA: blocked. Run only in MT5 Strategy Tester.");
      return INIT_FAILED;
   }

   if(InpFastEMA <= 0 || InpSlowEMA <= InpFastEMA ||
      InpRiskPercent <= 0.0 || InpDailyLossLimitPercent <= 0.0 ||
      InpMaxTradesPerDay < 1 || InpMaxConsecutiveLosses < 1)
      return INIT_PARAMETERS_INCORRECT;

   trade.SetExpertMagicNumber(InpMagic);
   trade.SetDeviationInPoints(20);

   hFast = iMA(_Symbol, InpTimeframe, InpFastEMA, 0, MODE_EMA, PRICE_CLOSE);
   hSlow = iMA(_Symbol, InpTimeframe, InpSlowEMA, 0, MODE_EMA, PRICE_CLOSE);
   hRSI  = iRSI(_Symbol, InpTimeframe, InpRSIPeriod, PRICE_CLOSE);
   hATR  = iATR(_Symbol, InpTimeframe, InpATRPeriod);

   if(hFast == INVALID_HANDLE || hSlow == INVALID_HANDLE ||
      hRSI == INVALID_HANDLE || hATR == INVALID_HANDLE)
      return INIT_FAILED;

   ResetDayIfNeeded();
   Print("TAKY PAPER EA initialized for ", _Symbol,
         ". Strategy Tester only; no live trading.");
   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason)
{
   if(hFast != INVALID_HANDLE) IndicatorRelease(hFast);
   if(hSlow != INVALID_HANDLE) IndicatorRelease(hSlow);
   if(hRSI  != INVALID_HANDLE) IndicatorRelease(hRSI);
   if(hATR  != INVALID_HANDLE) IndicatorRelease(hATR);
}

void OnTick()
{
   // Second safety gate in case the execution environment changes.
   if(!MQLInfoInteger(MQL_TESTER)) return;

   ResetDayIfNeeded();
   if(!DailyRiskAllowsTrading() || HasOpenPosition()) return;

   datetime barTime = iTime(_Symbol, InpTimeframe, 0);
   if(barTime == 0 || barTime == lastBar) return;
   lastBar = barTime;

   double fast[], slow[], rsi[], atr[];
   ArrayResize(fast, 2);
   ArrayResize(slow, 2);
   ArrayResize(rsi, 1);
   ArrayResize(atr, 1);
   ArraySetAsSeries(fast, true);
   ArraySetAsSeries(slow, true);
   ArraySetAsSeries(rsi, true);
   ArraySetAsSeries(atr, true);

   if(CopyBuffer(hFast, 0, 1, 2, fast) != 2 ||
      CopyBuffer(hSlow, 0, 1, 2, slow) != 2 ||
      CopyBuffer(hRSI, 0, 1, 1, rsi) != 1 ||
      CopyBuffer(hATR, 0, 1, 1, atr) != 1)
      return;

   bool buySignal  = (fast[1] <= slow[1] && fast[0] > slow[0] && rsi[0] >= 52.0);
   bool sellSignal = (fast[1] >= slow[1] && fast[0] < slow[0] && rsi[0] <= 48.0);
   if(!buySignal && !sellSignal) return;

   double stopDistance = atr[0] * InpStopATRMultiplier;
   if(stopDistance <= 0.0) return;

   double volume = CalculateVolume(stopDistance);
   if(volume <= 0.0)
   {
      Print("TAKY: calculated volume below broker minimum; trade skipped.");
      return;
   }

   int digits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
   double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);

   if(buySignal)
   {
      double sl = NormalizeDouble(ask - stopDistance, digits);
      double tp = NormalizeDouble(ask + stopDistance * InpRewardRisk, digits);
      if(!trade.Buy(volume, _Symbol, 0.0, sl, tp, "TAKY paper BUY"))
         Print("TAKY BUY rejected: ", trade.ResultRetcodeDescription());
   }
   else if(sellSignal)
   {
      double sl = NormalizeDouble(bid + stopDistance, digits);
      double tp = NormalizeDouble(bid - stopDistance * InpRewardRisk, digits);
      if(!trade.Sell(volume, _Symbol, 0.0, sl, tp, "TAKY paper SELL"))
         Print("TAKY SELL rejected: ", trade.ResultRetcodeDescription());
   }
}
