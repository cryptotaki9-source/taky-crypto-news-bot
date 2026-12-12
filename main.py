# -*- coding: utf-8 -*-
"""
TAKY CRYPTO SMART BOT
CoinGecko prices, technical indicators, crypto news,
global stock market opening/closing alerts.
Monitoring only: no trading orders are placed.
"""

import os
import json
import html
import re
import time
import requests
import feedparser

from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from email.utils import parsedate_to_datetime

# -------------------------
# SETTINGS
# -------------------------

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()

COINGECKO_API_KEY = os.getenv("COINGECKO_API_KEY", "").strip()
COINGECKO_BASE = "https://api.coingecko.com/api/v3"

COINS = {
    "BTC": {"id": "bitcoin", "name": "Bitcoin"},
    "XRP": {"id": "ripple", "name": "XRP"},
    "PROM": {"id": "prometeus", "name": "Prom"},
    "BNB": {"id": "binancecoin", "name": "BNB"},
    "ETH": {"id": "ethereum", "name": "Ethereum"},
    "EVAA": {"id": "evaa-protocol", "name": "EVAA Protocol"},
}

PRICE_ALERT_LIMIT = 5.0
STATE_FILE = "seen.json"
NEWS_MAX_AGE_MINUTES = 30
REQUEST_TIMEOUT = 25
MARKET_ALERT_WINDOW_MINUTES = 20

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

session = requests.Session()
session.headers.update({
    "User-Agent": "TAKY-CRYPTO-SMART-BOT/1.0",
    "accept": "application/json",
})

if COINGECKO_API_KEY:
    session.headers["x-cg-demo-api-key"] = COINGECKO_API_KEY


# -------------------------
# GENERAL HELPERS
# -------------------------

def log(message):
    print(message, flush=True)


def get_json(url, params=None):
    response = session.get(
        url,
        params=params,
        timeout=REQUEST_TIMEOUT
    )
    response.raise_for_status()
    return response.json()


def send_telegram(message):
    if not TOKEN or not CHAT_ID:
        raise RuntimeError(
            "Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID"
        )

    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"

    chunks = []

    while message:
        if len(message) <= 4000:
            chunks.append(message)
            break

        split_at = message.rfind("\n", 0, 4000)

        if split_at < 1000:
            split_at = 4000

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


def load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as file:
            state = json.load(file)

    except (OSError, ValueError):
        state = {}

    state.setdefault("news", [])
    state.setdefault("price_alerts", {})
    state.setdefault("market_events_sent", [])

    return state


def save_state(state):
    state["news"] = state.get("news", [])[-500:]

    with open(STATE_FILE, "w", encoding="utf-8") as file:
        json.dump(state, file, ensure_ascii=False)


# -------------------------
# TECHNICAL INDICATORS
# -------------------------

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
        return 100.0 if average_gain > 0 else 50.0

    relative_strength = average_gain / average_loss

    return 100 - (100 / (1 + relative_strength))


# -------------------------
# MARKET DATA
# -------------------------

def fetch_market_prices():
    ids = ",".join(
        item["id"] for item in COINS.values()
    )

    log("Requesting current prices from CoinGecko...")

    data = get_json(
        f"{COINGECKO_BASE}/coins/markets",
        params={
            "vs_currency": "usd",
            "ids": ids,
            "price_change_percentage": "24h",
            "precision": "full",
        },
    )

    return {
        coin["id"]: coin
        for coin in data
    }


def fetch_hourly_history(coin_id):
    data = get_json(
        f"{COINGECKO_BASE}/coins/{coin_id}/market_chart",
        params={
            "vs_currency": "usd",
            "days": "7"
        },
    )

    prices = data.get("prices", [])

    return [
        float(point[1])
        for point in prices
        if len(point) >= 2
    ]


def get_cached_history(state, coin_id):
    cache = state.setdefault("history_cache", {})

    item = cache.get(coin_id, {})

    now = int(time.time())

    if (
        item.get("fetched_at")
        and now - int(item["fetched_at"]) < 3600
    ):
        values = item.get("closes", [])

        if isinstance(values, list) and values:
            log(f"Using cached history for {coin_id}")

            return [
                float(value)
                for value in values
            ]

    values = fetch_hourly_history(coin_id)

    cache[coin_id] = {
        "fetched_at": now,
        "closes": values
    }

    return values


def market_report(state):
    lines = [
        "📊 TAKY CRYPTO SMART BOT",
        "تقرير السوق — المصدر: CoinGecko",
        "المؤشرات محسوبة على البيانات التاريخية المتاحة.",
        "",
    ]

    successful = 0

    alerts = state.setdefault("price_alerts", {})

    try:
        market_data = fetch_market_prices()

    except Exception as error:
        log(
            f"CoinGecko error: "
            f"{type(error).__name__}: {error}"
        )

        return (
            "📊 تقرير السوق\n"
            "❌ تعذر جلب الأسعار من CoinGecko.\n"
            f"الخطأ: {type(error).__name__}: {error}"
        )

    for symbol, config in COINS.items():

        coin_id = config["id"]

        log(f"Processing {symbol}...")

        ticker = market_data.get(coin_id)

        if not ticker:
            lines.append(
                f"🪙 {symbol}: لم تُرجع CoinGecko بيانات."
            )
            continue

        try:
            price = float(ticker["current_price"])

            change = ticker.get(
                "price_change_percentage_24h"
            )

            change = (
                float(change)
                if change is not None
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

                    ema9 = calculate_ema(closes, 9)
                    ema21 = calculate_ema(closes, 21)

                    rsi = calculate_rsi(closes, 14)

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
                log(
                    f"History error {symbol}: "
                    f"{history_error}"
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

                alert_message = (
                    f"🚨 تنبيه حركة سعر\n\n"
                    f"🪙 {symbol}\n"
                    f"📍 {direction_text}: {change:+.2f}% خلال 24 ساعة\n"
                    f"💵 السعر: {price:.10g} USD\n"
                    f"المصدر: CoinGecko"
                )

                send_telegram(alert_message)

                log(f"Price alert sent for {symbol}")

            alerts[symbol] = crossed

        except Exception as error:

            log(
                f"Market processing error {symbol}: "
                f"{type(error).__name__}: {error}"
            )

            lines.append(
                f"🪙 {symbol}: تعذر إكمال التقرير."
            )

    lines.extend([
        f"العملات التي جُلب سعرها: {successful}/{len(COINS)}",
        "",
        "⚠️ المؤشرات الفنية احتمالية وليست توصية تداول.",
        "⚠️ البوت للمراقبة فقط ولا ينفذ شراء أو بيع.",
    ])

    return "\n".join(lines)


# -------------------------
# GLOBAL MARKET OPEN/CLOSE ALERTS
# -------------------------

STOCK_MARKETS = [

    {
        "key": "tokyo",
        "name": "طوكيو (اليابان)",
        "timezone": "Asia/Tokyo",
        "open": "09:00",
        "close": "15:00"
    },

    {
        "key": "shanghai",
        "name": "شنغهاي (الصين)",
        "timezone": "Asia/Shanghai",
        "open": "09:30",
        "close": "15:00"
    },

    {
        "key": "hong_kong",
        "name": "هونغ كونغ",
        "timezone": "Asia/Hong_Kong",
        "open": "09:30",
        "close": "16:00"
    },

    {
        "key": "london",
        "name": "لندن (بريطانيا)",
        "timezone": "Europe/London",
        "open": "08:00",
        "close": "16:30"
    },

    {
        "key": "frankfurt",
        "name": "فرانكفورت (ألمانيا)",
        "timezone": "Europe/Berlin",
        "open": "09:00",
        "close": "17:30"
    },

    {
        "key": "paris",
        "name": "باريس (فرنسا)",
        "timezone": "Europe/Paris",
        "open": "09:00",
        "close": "17:30"
    },

    {
        "key": "new_york",
        "name": "نيويورك (NYSE)",
        "timezone": "America/New_York",
        "open": "09:30",
        "close": "16:00"
    },

    {
        "key": "nasdaq",
        "name": "ناسداك (الولايات المتحدة)",
        "timezone": "America/New_York",
        "open": "09:30",
        "close": "16:00"
    },
]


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
            ("CLOSE", market["close"])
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
                tzinfo=ZoneInfo(market["timezone"])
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

    # Forex: Sunday 17:00 to Friday 17:00 New York time.

    ny_now = now_utc.astimezone(
        ZoneInfo("America/New_York")
    )

    if ny_now.weekday() == 6:
        forex_clock = "17:00"
        forex_type = "OPEN"

    elif ny_now.weekday() == 4:
        forex_clock = "17:00"
        forex_type = "CLOSE"

    else:
        forex_clock = None
        forex_type = None

    if forex_clock:

        hour, minute = map(
            int,
            forex_clock.split(":")
        )

        forex_local = datetime(
            ny_now.year,
            ny_now.month,
            ny_now.day,
            hour,
            minute,
            tzinfo=ZoneInfo("America/New_York")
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
            "local_clock": forex_clock,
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

        if 0 <= minutes_after <= MARKET_ALERT_WINDOW_MINUTES:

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
                f"🔔 TAKY MARKET ALERT\n\n"
                f"{emoji} {label} {event['name']}\n"
                f"🕒 التوقيت في تونس: "
                f"{tunisia_time.strftime('%H:%M')}\n"
                f"📅 التاريخ: "
                f"{tunisia_time.strftime('%Y-%m-%d')}\n"
                f"🌍 توقيت السوق المحلي: "
                f"{event['local_clock']}\n"
                f"ℹ️ تنبيه حسب ساعات التداول المعتادة."
            )

            send_telegram(message)

            sent.add(event_key)
            newly_sent.append(event_key)

            log(
                f"Market {event['type']} alert sent: "
                f"{event['name']}"
            )

    state["market_events_sent"] = list(sent)[-1000:]

    if not newly_sent:
        log(
            "No market opening/closing event "
            "in the alert window."
        )


# -------------------------
# NEWS
# -------------------------

def clean_text(value):

    value = html.unescape(
        re.sub(r"<[^>]+>", " ", value or "")
    )

    return re.sub(r"\s+", " ", value).strip()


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

    except Exception:

        try:

            dt = datetime.fromisoformat(
                raw.replace("Z", "+00:00")
            )

            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)

            return dt.astimezone(timezone.utc)

        except Exception:
            return None


def classify_news(text):

    negative = [
        "hack", "exploit", "breach", "lawsuit",
        "ban", "delist", "bankruptcy", "fraud",
        "attack", "security incident",
        "investigation", "outage", "suspends",
    ]

    positive = [
        "approval", "approved", "partnership",
        "launch", "listing", "integration",
        "upgrade", "adoption", "record high",
    ]

    lowered = text.lower()

    negative_hits = sum(
        word in lowered
        for word in negative
    )

    positive_hits = sum(
        word in lowered
        for word in positive
    )

    if negative_hits > positive_hits:
        return "سلبية محتملة 🔴"

    if positive_hits > negative_hits:
        return "إيجابية محتملة 🟢"

    return "غير واضحة / تحتاج قراءة ⚪"


def news_report(state):

    now = datetime.now(timezone.utc)

    seen = set(state.get("news", []))

    candidates = []

    for feed_url in RSS_FEEDS:

        try:

            log(f"Reading RSS: {feed_url}")

            feed = feedparser.parse(feed_url)

            if getattr(feed, "bozo", False):

                log(
                    f"RSS warning for {feed_url}: "
                    f"{getattr(feed, 'bozo_exception', 'unknown')}"
                )

            for item in feed.entries[:30]:

                title = clean_text(
                    item.get("title", "")
                )

                summary = clean_text(
                    item.get("summary", "")
                )

                link = item.get("link", "")

                guid = (
                    item.get("id")
                    or item.get("guid")
                    or link
                    or title
                )

                if not title or guid in seen:
                    continue
            
