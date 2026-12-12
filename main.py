# -*- coding: utf-8 -*-
"""
TAKY CRYPTO SMART BOT
Price data: CoinGecko API
News: CoinDesk, Cointelegraph, Decrypt
Indicators: hourly EMA 9/21, RSI 14, support/resistance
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
from email.utils import parsedate_to_datetime

# -------------------------
# SETTINGS
# -------------------------

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()

# Optional CoinGecko Demo API key.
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
        result = value * alpha + result * (1 - alpha)

    return result


def calculate_rsi(values, period=14):
    if len(values) <= period:
        return None

    changes = [
        values[index] - values[index - 1]
        for index in range(1, len(values))
    ]

    recent = changes[-period:]

    average_gain = sum(
        max(change, 0) for change in recent
    ) / period

    average_loss = sum(
        max(-change, 0) for change in recent
    ) / period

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

    log(
        "Requesting current prices and 24h changes from CoinGecko..."
    )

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
            log(
                f"Using cached historical data for {coin_id}"
            )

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
        "المؤشرات محسوبة على البيانات التاريخية المتاحة (غالباً ساعية).",
        "",
    ]

    successful = 0
    alerts = state.setdefault("price_alerts", {})

    try:
        market_data = fetch_market_prices()

    except Exception as error:
        log(
            f"CoinGecko market request failed: "
            f"{type(error).__name__}: {error}"
        )

        return (
            "📊 تقرير السوق\n"
            "❌ تعذر جلب الأسعار من CoinGecko.\n"
            f"الخطأ: {type(error).__name__}: {error}\n"
            "يرجى مراجعة سجل GitHub Actions."
        )

    for symbol, config in COINS.items():
        coin_id = config["id"]

        log(
            f"Processing {symbol} ({coin_id})..."
        )

        ticker = market_data.get(coin_id)

        if not ticker:
            lines.append(
                f"🪙 {symbol}: لم تُرجع CoinGecko بيانات لهذا الأصل."
            )

            log(
                f"No market result returned for {symbol}"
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
                            direction = (
                                "ميل صاعد قصير المدى 📈"
                            )

                        elif (
                            ema9 < ema21
                            and price < ema9
                            and rsi > 30
                        ):
                            direction = (
                                "ميل هابط قصير المدى 📉"
                            )

                        else:
                            direction = (
                                "محايد / تذبذب ↔️"
                            )

                else:
                    log(
                        f"Not enough historical points for "
                        f"{symbol}: {len(closes)}"
                    )

            except Exception as history_error:
                log(
                    f"History error {symbol}: "
                    f"{type(history_error).__name__}: "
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
                    f"📍 {direction_text}: "
                    f"{change:+.2f}% خلال 24 ساعة\n"
                    f"💵 السعر: {price:.10g} USD\n"
                    f"المصدر: CoinGecko"
                )

                send_telegram(alert_message)

                log(
                    f"Price alert sent for {symbol}"
                )

            alerts[symbol] = crossed

        except Exception as error:
            log(
                f"Market processing error {symbol}: "
                f"{type(error).__name__}: {error}"
            )

            lines.append(
                f"🪙 {symbol}: تعذر إكمال التقرير "
                f"({type(error).__name__})."
            )

    lines.extend([
        f"العملات التي جُلب سعرها: "
        f"{successful}/{len(COINS)}",

        "",
        "⚠️ المؤشرات الفنية احتمالية وليست توصية تداول.",
        "⚠️ البوت للمراقبة فقط ولا ينفذ شراء أو بيع.",
    ])

    log(
        f"Market report completed: "
        f"{successful}/{len(COINS)}"
    )

    return "\n".join(lines)


# -------------------------
# NEWS
# -------------------------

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
            dt = dt.replace(
                tzinfo=timezone.utc
            )

        return dt.astimezone(timezone.utc)

    except Exception:
        try:
            dt = datetime.fromisoformat(
                raw.replace("Z", "+00:00")
            )

            if dt.tzinfo is None:
                dt = dt.replace(
                    tzinfo=timezone.utc
                )

            return dt.astimezone(timezone.utc)

        except Exception:
            return None


def classify_news(text):
    negative = [
        "hack", "exploit", "breach", "lawsuit", "ban", "delist",
        "bankruptcy", "fraud", "attack", "security incident",
        "investigation", "outage", "suspends",
    ]

    positive = [
        "approval", "approved", "partnership", "launch", "listing",
        "integration", "upgrade", "adoption", "record high",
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

    seen = set(
        state.get("news", [])
    )

    candidates = []

    for feed_url in RSS_FEEDS:
        try:
            log(
                f"Reading RSS: {feed_url}"
            )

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

                content = (
                    f"{title} {summary}"
                ).lower()

                matched = [
                    word
                    for word in KEYWORDS
                    if word in content
                ]

                if not matched:
                    continue

                published = get_publish_date(item)

                if published:
                    age = now - published

                    if (
                        age > timedelta(
                            minutes=NEWS_MAX_AGE_MINUTES
                        )
                        or age < timedelta(minutes=-5)
                    ):
                        continue

                candidates.append({
                    "guid": guid,
                    "title": title,
                    "summary": summary,
                    "link": link,
                    "date": published,
                    "matched": matched[:5],
                    "score": len(set(matched)),
                })

        except Exception as error:
            log(
                f"RSS error {feed_url}: "
                f"{type(error).__name__}: {error}"
            )

    unique = {}

    for item in candidates:
        unique[item["guid"]] = item

    selected = sorted(
        unique.values(),
        key=lambda item: (
            item["score"],
            item["date"]
            or datetime.min.replace(
                tzinfo=timezone.utc
            ),
        ),
        reverse=True,
    )[:5]

    for item in selected:
        seen.add(
            item["guid"]
        )

    state["news"] = list(seen)[-500:]

    if not selected:
        log(
            "No new matching news found."
        )

        return (
            "📰 الأخبار\n"
            "لا توجد أخبار جديدة مطابقة للفلتر "
            "خلال آخر 30 دقيقة."
        )

    blocks = []

    for item in selected:
        stamp = (
            item["date"].strftime(
                "%Y-%m-%d %H:%M UTC"
            )
            if item["date"]
            else "وقت النشر غير متاح"
        )

        priority = (
            "مرتفعة"
            if item["score"] >= 3
            else "متوسطة"
        )

        sentiment = classify_news(
            item["title"] + " " + item["summary"]
        )

        blocks.append(
            f"🚨 أولوية {priority} — {sentiment}\n"
            f"{item['title']}\n"
            f"وقت النشر: {stamp}\n"
            f"الملخص: "
            f"{(item['summary'] or 'لا يوجد ملخص')[:280]}\n"
            f"الكلمات المرتبطة: "
            f"{', '.join(item['matched'])}\n"
            f"المصدر: {item['link']}"
        )

    log(
        f"Selected {len(selected)} news items."
    )

    return (
        "📰 أخبار العملات الرقمية\n\n"
        + "\n\n────────────\n\n".join(blocks)
    )


# -------------------------
# MAIN
# -------------------------

def main():
    log(
        "Starting TAKY CRYPTO SMART BOT..."
    )

    if not TOKEN or not CHAT_ID:
        raise RuntimeError(
            "Telegram secrets are missing."
        )

    state = load_state()

    log(
        "Fetching market report..."
    )

    market = market_report(state)

    log(
        "Fetching news report..."
    )

    news = news_report(state)

    message = (
        market
        + "\n\n"
        + news
    )

    log(
        "Sending Telegram report..."
    )

    send_telegram(message)

    save_state(state)

    log(
        "Telegram report sent successfully."
    )

    log(
        "TAKY CRYPTO SMART BOT finished successfully."
    )


if __name__ == "__main__":
    main()
