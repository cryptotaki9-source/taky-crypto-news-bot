# -*- coding: utf-8 -*-
"""
TAKY CRYPTO SMART BOT
- CoinGecko prices and technical indicators
- Crypto price movement alerts
- Recent crypto news from RSS
- Global stock-market and forex session alerts
Monitoring only: this bot never places trading orders.
"""

import os
import re
import json
import html
import time
import logging
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

import requests
import feedparser


# =========================================================
# SETTINGS
# =========================================================

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()

COINGECKO_API_KEY = os.getenv("COINGECKO_API_KEY", "").strip()
COINGECKO_BASE = "https://api.coingecko.com/api/v3"

STATE_FILE = "seen.json"
REQUEST_TIMEOUT = 20

PRICE_ALERT_LIMIT = 5.0
NEWS_MAX_AGE_MINUTES = 1440  # Accept relevant news published in the last 24 hours
URGENT_MAX_AGE_MINUTES = 180  # Older breaking stories go to the hourly digest
NEWS_MAX_ITEMS_PER_FEED = 40
NEWS_MAX_SEND_PER_RUN = 10
PRICE_CHECK_INTERVAL_SECONDS = 3600
# GitHub Actions has a 5-minute minimum schedule interval; alerts are best-effort.
MARKET_PHASE_WINDOW_MINUTES = 3
MARKET_PREOPEN_SCHEDULES = {
    "58 8 * * 1-5",   # Tokyo 08:58 local
    "28 9 * * 1-5",   # Shanghai/Hong Kong 09:28 local; New York uses its own timezone
    "58 7 * * 1-5",   # London 07:58 local
    "58 8 * * 1-5",   # Frankfurt/Paris 08:58 local
    "58 16 * * 0",  # Forex weekly open: Sunday 16:58 New York time
}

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
    "https://www.theblock.co/rss.xml",
    "https://cryptoslate.com/feed/",
    "https://thedefiant.io/feed",
    "https://www.coinbase.com/blog/rss.xml",
    "https://blog.ethereum.org/feed.xml",
    "https://www.bitcoinmagazine.com/.rss/full/",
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

# ساعات التداول المعتادة، بالتوقيت المحلي لكل سوق.
# لا تشمل هذه القائمة العطلات الرسمية أو الإغلاقات الاستثنائية.
STOCK_MARKETS = [
    {"key": "tokyo", "name": "طوكيو (اليابان)", "timezone": "Asia/Tokyo",
     "open": "09:00", "close": "15:00"},
    {"key": "shanghai", "name": "شنغهاي (الصين)", "timezone": "Asia/Shanghai",
     "open": "09:30", "close": "15:00"},
    {"key": "hong_kong", "name": "هونغ كونغ", "timezone": "Asia/Hong_Kong",
     "open": "09:30", "close": "16:00"},
    {"key": "london", "name": "لندن (بريطانيا)", "timezone": "Europe/London",
     "open": "08:00", "close": "16:30"},
    {"key": "frankfurt", "name": "فرانكفورت (ألمانيا)", "timezone": "Europe/Berlin",
     "open": "09:00", "close": "17:30"},
    {"key": "paris", "name": "باريس (فرنسا)", "timezone": "Europe/Paris",
     "open": "09:00", "close": "17:30"},
    {"key": "new_york", "name": "نيويورك (NYSE)", "timezone": "America/New_York",
     "open": "09:30", "close": "16:00"},
    {"key": "nasdaq", "name": "ناسداك (الولايات المتحدة)", "timezone": "America/New_York",
     "open": "09:30", "close": "16:00"},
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


# =========================================================
# TELEGRAM AND STATE
# =========================================================

def send_telegram(message):
    if not TOKEN or not CHAT_ID:
        raise RuntimeError(
            "Missing GitHub Secrets: TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID"
        )

    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"

    # Telegram message limit is 4096 characters; keep a safety margin.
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
            raise RuntimeError(f"Telegram API error: {result}")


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
    state.setdefault("news_pending", [])
    state.setdefault("last_news_digest", 0)
    state.setdefault("last_price_check", 0)
    return state


def save_state(state):
    state["news"] = list(state.get("news", []))[-500:]
    state["market_events_sent"] = list(
        state.get("market_events_sent", [])
    )[-1000:]

    temp_file = STATE_FILE + ".tmp"
    with open(temp_file, "w", encoding="utf-8") as file:
        json.dump(state, file, ensure_ascii=False)
    os.replace(temp_file, STATE_FILE)


# =========================================================
# HTTP AND COINGECKO
# =========================================================

def get_json(url, params=None):
    response = session.get(
        url,
        params=params,
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()
    return response.json()


def fetch_market_prices():
    coin_ids = ",".join(item["id"] for item in COINS.values())
    logger.info("Requesting current prices from CoinGecko")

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
        raise RuntimeError("Unexpected response from CoinGecko")
    return {coin["id"]: coin for coin in data if coin.get("id")}


def fetch_hourly_history(coin_id):
    data = get_json(
        f"{COINGECKO_BASE}/coins/{coin_id}/market_chart",
        params={"vs_currency": "usd", "days": "7"},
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
        fetched_at = int(item.get("fetched_at", 0))
        values = item.get("closes", [])
    except (TypeError, ValueError):
        fetched_at, values = 0, []

    if fetched_at and now - fetched_at < 3600 and values:
        logger.info("Using cached history for %s", coin_id)
        return [float(value) for value in values]

    values = fetch_hourly_history(coin_id)
    cache[coin_id] = {"fetched_at": now, "closes": values}
    return values


# =========================================================
# TECHNICAL INDICATORS
# =========================================================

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

    average_gain = sum(max(change, 0) for change in recent) / period
    average_loss = sum(max(-change, 0) for change in recent) / period

    if average_loss == 0:
        return 100.0 if average_gain > 0 else 50.0

    relative_strength = average_gain / average_loss
    return 100 - (100 / (1 + relative_strength))
    # =========================================================
# CRYPTO MARKET REPORT AND PRICE ALERTS
# =========================================================

def check_price_alerts(state):
    """Send a complete price snapshot once per hour, plus threshold alerts."""
    now = int(time.time())
    last_check = int(state.get("last_price_check", 0) or 0)
    if now - last_check < PRICE_CHECK_INTERVAL_SECONDS:
        logger.info("Skipping price scan; next report is hourly")
        return

    try:
        market_data = fetch_market_prices()
    except Exception:
        logger.exception("Hourly price scan failed")
        return

    alerts = state.setdefault("price_alerts", {})
    lines = ["📊 تقرير أسعار العملات — TAKY", ""]
    unusual = []

    for symbol, config in COINS.items():
        ticker = market_data.get(config["id"])
        if not ticker:
            lines.append(f"• {symbol}: تعذر جلب السعر حالياً")
            continue
        try:
            price = float(ticker["current_price"])
            raw_change = ticker.get("price_change_percentage_24h")
            change = float(raw_change) if raw_change is not None else None
        except (TypeError, ValueError, KeyError):
            lines.append(f"• {symbol}: بيانات السعر غير مكتملة")
            continue

        change_text = f"{change:+.2f}%" if change is not None else "غير متاح"
        lines.append(f"• {symbol}: ${price:,.8g} | 24h: {change_text}")
        if change is None:
            continue
        side = "UP" if change >= PRICE_ALERT_LIMIT else ("DOWN" if change <= -PRICE_ALERT_LIMIT else "NORMAL")
        previous = alerts.get(symbol, "NORMAL")
        if side != "NORMAL" and side != previous:
            emoji = "🚀" if side == "UP" else "⚠️"
            unusual.append(f"{emoji} حركة غير عادية — {symbol}: {change:+.2f}% خلال 24 ساعة")
        alerts[symbol] = side

    lines.extend(["", "المصدر: CoinGecko", "هذا تقرير متابعة وليس توصية تداول."])
    send_telegram("\n".join(lines))
    for message in unusual:
        send_telegram(message)
    state['last_price_check'] = now
    logger.info("Hourly price report sent; unusual alerts: %s", len(unusual))

# =========================================================
# GLOBAL STOCK MARKET AND FOREX ALERTS
# =========================================================

def market_event_candidates(now_utc):
    events = []

    for market in STOCK_MARKETS:
        local_now = now_utc.astimezone(ZoneInfo(market["timezone"]))

        # Weekdays only. Public holidays and special sessions are not checked.
        if local_now.weekday() >= 5:
            continue

        for event_type, clock in (
            ("OPEN", market["open"]),
            ("CLOSE", market["close"]),
        ):
            hour, minute = map(int, clock.split(":"))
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
                "time_utc": event_local.astimezone(timezone.utc),
                "local_clock": clock,
            })

    # Approximate weekly forex session: Sunday 17:00 to Friday 17:00 New York.
    ny_now = now_utc.astimezone(ZoneInfo(FOREX_TIMEZONE))
    forex_type = None

    if ny_now.weekday() == 6:
        forex_type = "OPEN"
    elif ny_now.weekday() == 4:
        forex_type = "CLOSE"

    if forex_type:
        clock = "17:00"
        hour, minute = map(int, clock.split(":"))
        forex_local = datetime(
            ny_now.year,
            ny_now.month,
            ny_now.day,
            hour,
            minute,
            tzinfo=ZoneInfo(FOREX_TIMEZONE),
        )
        events.append({
            "key": f"forex:{forex_type}:{ny_now.date().isoformat()}",
            "name": "سوق الفوركس العالمي",
            "type": forex_type,
            "time_utc": forex_local.astimezone(timezone.utc),
            "local_clock": clock,
        })

    return events


def check_market_events(state):
    now_utc = datetime.now(timezone.utc)
    sent = set(state.get("market_events_sent", []))
    newly_sent = []

    for event in market_event_candidates(now_utc):
        base_key = event["key"]
        minutes_until = (event['time_utc'] - now_utc).total_seconds() / 60
        tunisia_time = event["time_utc"].astimezone(ZoneInfo("Africa/Tunis"))

        if event["type"] == "OPEN":
            phases = []
            if (os.getenv("GITHUB_EVENT_SCHEDULE", "") in MARKET_PREOPEN_SCHEDULES\n                    and 0 < minutes_until <= MARKET_PHASE_WINDOW_MINUTES):
                phases.append(("PRE", "⏳ تنبيه مسبق: الافتتاح قريب"))
            if -MARKET_PHASE_WINDOW_MINUTES <= minutes_until <= 0:
                phases.append(("OPEN", "🟢 تم افتتاح السوق"))
        else:
            phases = []
            minutes_after = -minutes_until
            if 0 <= minutes_after <= MARKET_PHASE_WINDOW_MINUTES:
                phases.append(("CLOSE", "🔴 إغلاق السوق"))

        for phase, title in phases:
            event_key = f"{base_key}:{phase}"
            if event_key in sent:
                continue
            note = "تنبيه تقريبي؛ قد يتأثر بتأخير تشغيل GitHub Actions." if phase == "PRE" else "حسب ساعات التداول المعتادة، دون التحقق من العطلات."
            message = (
                "🔔 TAKY MARKET ALERT\n\n"
                f"{title}\n"
                f"🏛️ {event['name']}\n"
                f"🕒 موعد السوق بتوقيت تونس: {tunisia_time.strftime('%H:%M')}\n"
                f"📅 {tunisia_time.strftime('%Y-%m-%d')}\n"
                f"🌍 توقيت السوق المحلي: {event['local_clock']}\n"
                f"ℹ️ {note}"
            )
            send_telegram(message)
            sent.add(event_key)
            newly_sent.append(event_key)
            logger.info("Market %s phase sent: %s", phase, event["name"])

    state["market_events_sent"] = list(sent)[-1500:]
    if not newly_sent:
        logger.info("No market event inside an alert window")

# =========================================================
# CRYPTO NEWS
# =========================================================

def clean_text(value):
    value = html.unescape(re.sub(r"<[^>]+>", " ", value or ""))
    return re.sub(r"\s+", " ", value).strip()


def get_publish_date(item):
    parsed = item.get("published_parsed") or item.get("updated_parsed")

    if parsed:
        try:
            return datetime(*parsed[:6], tzinfo=timezone.utc)
        except (TypeError, ValueError):
            pass

    raw = item.get("published") or item.get("updated") or ""
    if not raw:
        return None

    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except (TypeError, ValueError):
            return None
def classify_news(text):
    lowered = text.lower()

    urgent_terms = [
        "hack", "hacked", "exploit", "security breach", "data breach",
        "withdrawals suspended", "withdrawal suspension", "exchange halted",
        "exchange suspends", "delisting", "delisted", "bankruptcy",
        "insolvency", "sec sues", "charged by sec", "lawsuit",
        "etf approved", "etf approval", "etf rejected", "protocol exploit",
        "bridge exploit", "重大", "emergency",
    ]
    important_terms = [
        "binance lists", "binance listing", "listed on binance",
        "partnership", "integration", "mainnet", "network upgrade",
        "token unlock", "funding round", "institutional adoption",
        "regulatory", "regulation", "court ruling", "interest rate",
        "federal reserve", "fed decision", "inflation data",
        "product launch", "launches", "acquisition", "airdrop",
    ]

    if any(term in lowered for term in urgent_terms):
        return "URGENT"
    if any(term in lowered for term in important_terms):
        return "IMPORTANT"

    # This classifier is called only after an item matches a monitored asset
    # or major-market keyword, so retain it for the hourly digest.
    return "IMPORTANT"


def news_report(state):
    now = datetime.now(timezone.utc)
    seen = set(state.get("news", []))
    pending = state.setdefault("news_pending", [])
    candidates = []

    for feed_url in RSS_FEEDS:
        try:
            logger.info("Reading RSS: %s", feed_url)
            feed = feedparser.parse(feed_url)

            if getattr(feed, "bozo", False):
                logger.warning("RSS warning for %s: %s", feed_url,
                               getattr(feed, "bozo_exception", "unknown"))

            for item in feed.entries[:NEWS_MAX_ITEMS_PER_FEED]:
                title = clean_text(item.get("title", ""))
                summary = clean_text(item.get("summary", ""))
                link = item.get("link", "")
                guid = str(item.get("id") or item.get("guid") or link or title)

                if not title or guid in seen:
                    continue

                searchable = f"{title} {summary}".lower()
                if not any(keyword in searchable for keyword in KEYWORDS):
                    continue

                published = get_publish_date(item)
                # Some RSS publishers omit dates. Treat current feed entries as
                # newly observed instead of silently discarding them.
                if published is None:
                    published = now

                age_minutes = (now - published).total_seconds() / 60
                if age_minutes < -5 or age_minutes > NEWS_MAX_AGE_MINUTES:
                    continue

                severity = classify_news(searchable)
                # A serious event is not necessarily breaking news when it is old.
                # Keep older incidents in the hourly digest instead of sending a stale alert.
                if severity == "URGENT" and age_minutes > URGENT_MAX_AGE_MINUTES:
                    severity = "IMPORTANT"

                candidates.append({
                    "guid": guid,
                    "title": title,
                    "summary": summary[:700],
                    "link": link,
                    "published": published.isoformat(),
                    "age": max(0, int(age_minutes)),
                    "severity": severity,
                })

        except Exception as error:
            logger.warning("RSS feed failed (%s): %s", feed_url, error)

    candidates.sort(key=lambda item: item["published"], reverse=True)

    # Every newly discovered story matching a monitored asset is sent immediately.
    # Unsent overflow is deliberately not marked as seen and will be retried next scan.
    sent_this_run = 0
    for item in candidates:
        if sent_this_run >= NEWS_MAX_SEND_PER_RUN:
            break
        label = "🚨 خبر عاجل" if item["severity"] == "URGENT" else "📰 خبر جديد"
        message = f"{label} — TAKY CRYPTO NEWS\n\n📌 {item['title']}\n⏱️ منذ: {item['age']} دقيقة"
        if item.get("summary"):
            message += f"\n\n📝 {item['summary'][:500]}"
        if item.get("link"):
            message += f"\n\n🔗 المصدر: {item['link']}"
        try:
            send_telegram(message)
            seen.add(item["guid"])
            sent_this_run += 1
        except Exception:
            logger.exception("Could not send news item: %s", item["title"])

    state["news_pending"] = []
    state["news"] = list(seen)[-1000:]

    logger.info(
        "News scan complete; new=%s pending=%s",
        len(candidates), len(state["news_pending"])
    )


# =========================================================
# MAIN
# =========================================================

def main():
    if not TOKEN or not CHAT_ID:
        raise RuntimeError(
            "Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID in GitHub Secrets"
        )

    logger.info("Starting TAKY CRYPTO SMART BOT")
    state = load_state()

    # One-time end-to-end Telegram delivery check.
    if not state.get("telegram_delivery_test_sent"):
        try:
            send_telegram(
                "✅ TAKY CRYPTO NEWS BOT متصل بنجاح!\n"
                "وصل اختبار الإرسال إلى Telegram. سأرسل الأخبار المهمة "
                "والتنبيهات العاجلة فقط، دون تقارير أسعار متكررة."
            )
            state["telegram_delivery_test_sent"] = True
            logger.info("Telegram delivery test sent successfully")
        except Exception:
            logger.exception("Telegram delivery test failed")
            # Retry on the next scheduled run if Telegram is unavailable.

    # Market-session notifications are checked on each scheduled run.
    try:
        check_market_events(state)

        # Dedicated timezone-aware schedule starts two minutes before each open.
        # Wait only for those dedicated events, then issue the opening alert.
        schedule = os.getenv("GITHUB_EVENT_SCHEDULE", "")
        if schedule in MARKET_PREOPEN_SCHEDULES:
            now_utc = datetime.now(timezone.utc)
            upcoming = [
                event for event in market_event_candidates(now_utc)
                if event["type"] == "OPEN"
                and 0 < (event["time_utc"] - now_utc).total_seconds() <= 180
            ]
            if upcoming:
                next_open = min(upcoming, key=lambda event: event["time_utc"])
                delay = max(0, (next_open["time_utc"] - datetime.now(timezone.utc)).total_seconds())
                if delay > 0:
                    logger.info("Waiting %.1f seconds for exact market opening alert", delay)
                    time.sleep(delay)
                check_market_events(state)
    except Exception:
        logger.exception("Market-session alert section failed")

    # Price scans run hourly only; no five-minute price reports.
    try:
        check_price_alerts(state)
    except Exception:
        logger.exception("Price alert section failed")

    # All matching news is sent immediately when discovered.
    try:
        news_report(state)
    except Exception:
        logger.exception("News section failed")

    try:
        save_state(state)
        logger.info("State saved successfully")
    except Exception:
        logger.exception("Could not save state")

    logger.info("TAKY CRYPTO SMART BOT finished")


if __name__ == "__main__":
    main()
