# -*- coding: utf-8 -*-
"""
TAKY CRYPTO SMART BOT
CoinGecko + Technical Analysis + Crypto News
Global Market Opening/Closing Alerts
Monitoring only - No trading orders.
"""

import os
import re
import json
import html
import time
import logging
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

import requests
import feedparser


# =====================================================
# SETTINGS
# =====================================================

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()

COINGECKO_API_KEY = os.getenv("COINGECKO_API_KEY", "").strip()
COINGECKO_BASE = "https://api.coingecko.com/api/v3"

STATE_FILE = "seen.json"
REQUEST_TIMEOUT = 20

PRICE_ALERT_LIMIT = 5.0
NEWS_MAX_AGE_MINUTES = 30
NEWS_MAX_ITEMS_PER_FEED = 30
NEWS_MAX_SEND_PER_RUN = 8
MARKET_ALERT_WINDOW_MINUTES = 20

COINS = {
    "BTC": {"id": "bitcoin", "name": "Bitcoin"},
    "XRP": {"id": "ripple", "name": "XRP"},
    "PROM": {"id": "prometeus", "name": "Prom"},
    "BNB": {"id": "binancecoin", "name": "BNB"},
    "ETH": {"id": "ethereum", "name": "Ethereum"},
    "EVAA": {"id": "evaa-protocol", "name": "EVAA Protocol"},
}

RSS_FEEDS = [
    "https://www.coindesk.com/arc/outboundfeeds/rss/",
    "https://cointelegraph.com/rss",
    "https://decrypt.co/feed",
]

KEYWORDS = [
    "bitcoin", "btc", "ethereum", "eth", "xrp", "ripple",
    "bnb", "binance", "prom", "prometeus", "evaa",
    "sec", "etf", "fed", "federal reserve", "interest rate",
    "inflation", "hack", "exploit", "security", "breach",
    "listing", "delisting", "partnership", "lawsuit",
    "regulation", "approval", "liquidation", "bankruptcy",
    "upgrade", "mainnet", "launch", "acquisition",
]

STOCK_MARKETS = [
    {
        "key": "tokyo",
        "name": "طوكيو (اليابان)",
        "timezone": "Asia/Tokyo",
        "open": "09:00",
        "close": "15:00",
    },
    {
        "key": "shanghai",
        "name": "شنغهاي (الصين)",
        "timezone": "Asia/Shanghai",
        "open": "09:30",
        "close": "15:00",
    },
    {
        "key": "hong_kong",
        "name": "هونغ كونغ",
        "timezone": "Asia/Hong_Kong",
        "open": "09:30",
        "close": "16:00",
    },
    {
        "key": "london",
        "name": "لندن (بريطانيا)",
        "timezone": "Europe/London",
        "open": "08:00",
        "close": "16:30",
    },
    {
        "key": "frankfurt",
        "name": "فرانكفورت (ألمانيا)",
        "timezone": "Europe/Berlin",
        "open": "09:00",
        "close": "17:30",
    },
    {
        "key": "paris",
        "name": "باريس (فرنسا)",
        "timezone": "Europe/Paris",
        "open": "09:00",
        "close": "17:30",
    },
    {
        "key": "new_york",
        "name": "نيويورك (NYSE)",
        "timezone": "America/New_York",
        "open": "09:30",
        "close": "16:00",
    },
    {
        "key": "nasdaq",
        "name": "ناسداك (الولايات المتحدة)",
        "timezone": "America/New_York",
        "open": "09:30",
        "close": "16:00",
    },
]

FOREX_TIMEZONE = "America/New_York"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

logger = logging.getLogger("taky-bot")

session = requests.Session()

session.headers.update({
    "User-Agent": "TAKY-CRYPTO-SMART-BOT/2.0",
    "Accept": "application/json",
})

if COINGECKO_API_KEY:
    session.headers["x-cg-demo-api-key"] = COINGECKO_API_KEY


# =====================================================
# TELEGRAM
# =====================================================

def send_telegram(message):

    if not TOKEN or not CHAT_ID:
        raise RuntimeError(
            "Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID"
        )

    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"

    chunks = []

    while message:

        if len(message) <= 3900:
            chunks.append(message)
            break

        split_at = message.rfind("\n", 0, 3900)

        if split_at < 1000:
            split_at = 3900

        chunks.append(message[:split_at])

        message = message[split_at:].lstrip()

    for chunk in chunks:

        response = session.post(
            url,
            data={
                "chat_id": CHAT_ID,
                "text": chunk,
                "disable_web_page_preview": True,
            },
            timeout=REQUEST_TIMEOUT,
        )

        response.raise_for_status()

        result = response.json()

        if not result.get("ok"):
            raise RuntimeError(
                f"Telegram API error: {result}"
            )


# =====================================================
# STATE
# =====================================================

def load_state():

    try:

        with open(STATE_FILE, "r", encoding="utf-8") as file:
            state = json.load(file)

        if not isinstance(state, dict):
            state = {}

    except (OSError, ValueError, TypeError):

        state = {}

    state.setdefault("news", [])
    state.setdefault("price_alerts", {})
    state.setdefault("market_events_sent", [])
    state.setdefault("history_cache", {})

    return state


def save_state(state):

    state["news"] = list(
        state.get("news", [])
    )[-500:]

    state["market_events_sent"] = list(
        state.get("market_events_sent", [])
    )[-1000:]

    temp_file = STATE_FILE + ".tmp"

    with open(temp_file, "w", encoding="utf-8") as file:
        json.dump(state, file, ensure_ascii=False)

    os.replace(temp_file, STATE_FILE)


# =====================================================
# HTTP
# =====================================================

def get_json(url, params=None):

    response = session.get(
        url,
        params=params,
        timeout=REQUEST_TIMEOUT,
    )

    response.raise_for_status()

    return response.json()


# =====================================================
# COINGECKO
# =====================================================

def fetch_market_prices():

    coin_ids = ",".join(
        item["id"] for item in COINS.values()
    )

    logger.info("Requesting prices from CoinGecko")

    data = get_json(
        f"{COINGECKO_BASE}/coins/markets",
        params={
            "vs_currency": "usd",
            "ids": coin_ids,
            "price_change_percentage": "24h",
            "precision": "full",
        },
    )

    if not isinstance(data, list):
        raise RuntimeError(
            "Unexpected CoinGecko response"
        )

    return {
        coin["id"]: coin
        for coin in data
        if coin.get("id")
    }


def fetch_hourly_history(coin_id):

    data = get_json(
        f"{COINGECKO_BASE}/coins/{coin_id}/market_chart",
        params={
            "vs_currency": "usd",
            "days": "7",
        },
    )

    return [
        float(point[1])
        for point in data.get("prices", [])
        if isinstance(point, list) and len(point) >= 2
    ]


def get_cached_history(state, coin_id):

    cache = state.setdefault("history_cache", {})

    item = cache.get(coin_id, {})

    now = int(time.time())

    try:

        fetched_at = int(
            item.get("fetched_at", 0)
        )

        values = item.get("closes", [])

    except (TypeError, ValueError):

        fetched_at = 0
        values = []

    if (
        fetched_at
        and now - fetched_at < 3600
        and values
    ):

        logger.info(
            "Using cached history for %s",
            coin_id,
        )

        return [
            float(value)
            for value in values
        ]

    values = fetch_hourly_history(coin_id)

    cache[coin_id] = {
        "fetched_at": now,
        "closes": values,
    }

    return values


# =====================================================
# TECHNICAL INDICATORS
# =====================================================

def calculate_ema(values, period):

    if len(values) < period:
        return None

    alpha = 2 / (period + 1)

    result = sum(values[:period]) / period

    for value in values[period:]:

        result = (
            value * alpha
            + result * (1 - alpha)
        )

    return result


def calculate_rsi(values, period=14):

    if len(values) <= period:
        return None

    changes = [
        values[index] - values[index - 1]
        for index in range(1, len(values))
    ]

    recent = changes[-period:]

    average_gain = (
        sum(max(change, 0) for change in recent)
        / period
    )

    average_loss = (
        sum(max(-change, 0) for change in recent)
        / period
    )

    if average_loss == 0:

        return (
            100.0
            if average_gain > 0
            else 50.0
        )

    relative_strength = (
        average_gain / average_loss
    )

    return 100 - (
        100 / (1 + relative_strength)
    )


# =====================================================
# CRYPTO REPORT
# =====================================================

def market_report(state):

    lines = [
        "📊 TAKY CRYPTO SMART BOT",
        "تقرير السوق — المصدر: CoinGecko",
        "المؤشرات محسوبة من البيانات التاريخية المتاحة.",
        "",
    ]

    alerts = state.setdefault(
        "price_alerts",
        {}
    )

    try:

        market_data = fetch_market_prices()

    except Exception as error:

        logger.exception(
            "CoinGecko price request failed"
        )

        return (
            "📊 TAKY CRYPTO SMART BOT\n"
            "❌ تعذر جلب الأسعار من CoinGecko.\n"
            f"الخطأ: {type(error).__name__}: {error}"
        )

    successful = 0

    for symbol, config in COINS.items():

        coin_id = config["id"]

        logger.info(
            "Processing %s",
            symbol
        )

        ticker = market_data.get(coin_id)

        if not ticker:

            lines.append(
                f"🪙 {symbol}: لم تُرجع CoinGecko بيانات."
            )

            lines.append("")

            continue

        try:

            price = float(
                ticker["current_price"]
            )

            raw_change = ticker.get(
                "price_change_percentage_24h"
            )

            change = (
                float(raw_change)
                if raw_change is not None
                else None
            )

            ema9 = None
            ema21 = None
            rsi = None
            support = None
            resistance = None

            direction = "المؤشرات غير متاحة"

            try:

                closes = get_cached_history(
                    state,
                    coin_id
                )

                if len(closes) >= 21:

                    ema9 = calculate_ema(
                        closes,
                        9
                    )

                    ema21 = calculate_ema(
                        closes,
                        21
                    )

                    rsi = calculate_rsi(
                        closes,
                        14
                    )

                    recent = closes[-20:]

                    support = min(recent)
                    resistance = max(recent)

                    if (
                        ema9 is not None
                        and ema21 is not None
                        and rsi is not None
                    ):

                        if (
                            ema9 > ema21
                            and price > ema9
                            and rsi < 70
                        ):

                            direction = "ميل صاعد 📈"

                        elif (
                            ema9 < ema21
                            and price < ema9
                            and rsi > 30
                        ):

                            direction = "ميل هابط 📉"

                        else:

                            direction = "محايد / تذبذب ↔️"

            except Exception as history_error:

                logger.warning(
                    "History error for %s: %s",
                    symbol,
                    history_error,
                )

            change_text = (
                f"{change:+.2f}%"
                if change is not None
                else "غير متاح"
            )

            lines.extend([
                f"🪙 {symbol} — {config['name']}",
                f"💵 السعر: {price:.10g} USD",
                f"📊 التغير خلال 24 ساعة: {change_text}",
                f"🧭 الاتجاه: {direction}",

                (
                    f"RSI 14: {rsi:.2f}"
                    if rsi is not None
                    else "RSI 14: غير متاح"
                ),

                (
                    f"EMA 9: {ema9:.10g}"
                    if ema9 is not None
                    else "EMA 9: غير متاح"
                ),

                (
                    f"EMA 21: {ema21:.10g}"
                    if ema21 is not None
                    else "EMA 21: غير متاح"
                ),

                (
                    f"الدعم التقريبي: {support:.10g} USD"
                    if support is not None
                    else "الدعم: غير متاح"
                ),

                (
                    f"المقاومة التقريبية: {resistance:.10g} USD"
                    if resistance is not None
                    else "المقاومة: غير متاح"
                ),

                "",
            ])

            successful += 1

            crossed = (
                change is not None
                and abs(change) >= PRICE_ALERT_LIMIT
            )

            was_active = bool(
                alerts.get(symbol, False)
            )

            if crossed and not was_active:

                direction_text = (
                    "ارتفاع"
                    if change > 0
                    else "انخفاض"
                )

                send_telegram(
                    "🚨 تنبيه حركة سعر\n\n"
                    f"🪙 {symbol}\n"
                    f"📍 {direction_text}: {change:+.2f}% خلال 24 ساعة\n"
                    f"💵 السعر: {price:.10g} USD\n"
                    "المصدر: CoinGecko"
                )

                logger.info(
                    "Price alert sent for %s",
                    symbol
                )

            alerts[symbol] = crossed

        except Exception as error:

            logger.exception(
                "Market processing error for %s",
                symbol
            )

            lines.extend([
                f"🪙 {symbol}: تعذر إكمال التقرير ({type(error).__name__}).",
                "",
            ])

    lines.extend([
        f"العملات التي جُلب سعرها: {successful}/{len(COINS)}",
        "",
        "⚠️ المؤشرات الفنية احتمالية وليست توصية تداول.",
        "⚠️ البوت للمراقبة فقط ولا ينفذ شراء أو بيع.",
    ])

    return "\n".join(lines)


# =====================================================
# GLOBAL MARKET ALERTS
# =====================================================

def market_event_candidates(now_utc):

    events = []

    for market in STOCK_MARKETS:

        local_now = now_utc.astimezone(
            ZoneInfo(market["timezone"])
        )

        if local_now.weekday() >= 5:
            continue

        for event_type, clock in (
            ("OPEN", market["open"]),
            ("CLOSE", market["close"]),
        ):

            hour, minute = map(
                int,
                clock.split(":")
            )

            event_local = datetime(
                local_now.year,
                local_now.month,
                local_now.day,
                hour,
                minute,
                tzinfo=ZoneInfo(market["timezone"]),
            )

            events.append({
                "key": (
                    f"{market['key']}:{event_type}:"
                    f"{local_now.date().isoformat()}"
                ),
                "name": market["name"],
                "type": event_type,
                "time_utc": event_local.astimezone(
                    timezone.utc
                ),
                "local_clock": clock,
            })

    ny_now = now_utc.astimezone(
        ZoneInfo(FOREX_TIMEZONE)
    )

    forex_type = None

    if ny_now.weekday() == 6:
        forex_type = "OPEN"

    elif ny_now.weekday() == 4:
        forex_type = "CLOSE"

    if forex_type:

        clock = "17:00"

        hour, minute = map(
            int,
            clock.split(":")
        )

        forex_local = datetime(
            ny_now.year,
            ny_now.month,
            ny_now.day,
            hour,
            minute,
            tzinfo=ZoneInfo(FOREX_TIMEZONE),
        )

        events.append({
            "key": (
                f"forex:{forex_type}:"
                f"{ny_now.date().isoformat()}"
            ),
            "name": "سوق الفوركس العالمي",
            "type": forex_type,
            "time_utc": forex_local.astimezone(
                timezone.utc
            ),
            "local_clock": clock,
        })

    return events


def check_market_events(state):

    now_utc = datetime.now(timezone.utc)

    sent = set(
        state.get("market_events_sent", [])
    )

    newly_sent = []

    for event in market_event_candidates(now_utc):

        event_key = event["key"]

        if event_key in sent:
            continue

        minutes_after = (
            now_utc - event["time_utc"]
        ).total_seconds() / 60

        if (
            0 <= minutes_after
            <= MARKET_ALERT_WINDOW_MINUTES
        ):

            is_open = event["type"] == "OPEN"

            label = (
                "افتتاح"
                if is_open
                else "إغلاق"
            )

            emoji = (
                "🟢"
                if is_open
                else "🔴"
            )

            tunisia_time = event["time_utc"].astimezone(
                ZoneInfo("Africa/Tunis")
            )

            message = (
                "🔔 TAKY MARKET ALERT\n\n"
                f"{emoji} {label} {event['name']}\n"
                f"🕒 التوقيت في تونس: {tunisia_time.strftime('%H:%M')}\n"
                f"📅 التاريخ: {tunisia_time.strftime('%Y-%m-%d')}\n"
                f"🌍 توقيت السوق المحلي: {event['local_clock']}\n"
                "ℹ️ حسب ساعات التداول المعتادة، دون التحقق من العطلات."
            )

            send_telegram(message)

            sent.add(event_key)

            newly_sent.append(event_key)

            logger.info(
                "Market %s alert sent: %s",
                event["type"],
                event["name"],
            )

    state["market_events_sent"] = list(sent)[-1000:]

    if not newly_sent:

        logger.info(
            "No market opening/closing event in alert window"
        )


# =====================================================
# NEWS
# =====================================================

def clean_text(value):

    value = html.unescape(
        re.sub(r"<[^>]+>", " ", value or "")
    )

    return re.sub(
        r"\s+",
        " ",
        value
    ).strip()


def get_publish_date(item):

    parsed = (
        item.get("published_parsed")
        or item.get("updated_parsed")
    )

    if parsed:

        try:

            return datetime(
                *parsed[:6],
                tzinfo=timezone.utc
            )

        except (TypeError, ValueError):
            pass

    raw = (
        item.get("published")
        or item.get("updated")
        or ""
    )

    if not raw:
        return None

    try:

        dt = parsedate_to_datetime(raw)

        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)

        return dt.astimezone(timezone.utc)

    except (TypeError, ValueError, OverflowError):

        try:

            dt = datetime.fromisoformat(
                raw.replace("Z", "+00:00")
            )

            if dt.tzinfo is None:
                dt = dt.rep
