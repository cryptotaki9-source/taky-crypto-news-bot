# -*- coding: utf-8 -*-

import os
import re
import html
import requests
import feedparser

from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime


# =========================
# SETTINGS
# =========================

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()

BASE = "https://data-api.binance.vision"
TELEGRAM_URL = f"https://api.telegram.org/bot{TOKEN}/sendMessage"

COINS = {
    "BTC": "BTCUSDT",
    "XRP": "XRPUSDT",
    "PROM": "PROMUSDT",
    "BNB": "BNBUSDT",
    "ETH": "ETHUSDT",
    "EVAA": "EVAAUSDT",
}

RSS_FEEDS = [
    "https://www.coindesk.com/arc/outboundfeeds/rss/",
    "https://cointelegraph.com/rss",
    "https://decrypt.co/feed",
]

KEYWORDS = [
    "bitcoin", "btc", "ethereum", "eth", "xrp", "ripple",
    "bnb", "binance", "prom", "evaa",
    "sec", "etf", "fed", "federal reserve",
    "interest rate", "inflation",
    "hack", "exploit", "security", "breach",
    "listing", "delisting", "partnership",
    "lawsuit", "regulation", "approval",
    "liquidation", "bankruptcy", "upgrade",
    "mainnet", "launch", "acquisition",
]

SESSION = requests.Session()

SESSION.headers.update({
    "User-Agent": "Mozilla/5.0 CryptoMonitor/2.0"
})


# =========================
# TELEGRAM
# =========================

def send_telegram(message):

    if not TOKEN or not CHAT_ID:
        raise RuntimeError(
            "Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID"
        )

    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"

    response = SESSION.post(
        url,
        data={
            "chat_id": CHAT_ID,
            "text": message,
            "disable_web_page_preview": True,
        },
        timeout=25,
    )

    response.raise_for_status()

    result = response.json()

    if not result.get("ok"):
        raise RuntimeError(f"Telegram error: {result}")

    return True


# =========================
# BINANCE PUBLIC DATA
# =========================

def binance_request(endpoint, params):

    url = BASE + endpoint

    response = SESSION.get(
        url,
        params=params,
        timeout=20,
    )

    response.raise_for_status()

    return response.json()


# =========================
# TECHNICAL INDICATORS
# =========================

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
        values[i] - values[i - 1]
        for i in range(1, len(values))
    ]

    recent = changes[-period:]

    gains = [
        max(change, 0)
        for change in recent
    ]

    losses = [
        max(-change, 0)
        for change in recent
    ]

    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period

    if avg_loss == 0:
        return 100 if avg_gain > 0 else 50

    rs = avg_gain / avg_loss

    return 100 - (100 / (1 + rs))


# =========================
# MARKET REPORT
# =========================

def market_report():

    lines = [
        "📊 تقرير أسعار العملات",
        "المصدر: Binance Spot",
        "الفاصل الزمني: 5 دقائق",
        "",
    ]

    successful = 0

    for name, symbol in COINS.items():

        try:

            ticker = binance_request(
                "/api/v3/ticker/price",
                {"symbol": symbol}
            )

            price = float(ticker["price"])

            candles = binance_request(
                "/api/v3/klines",
                {
                    "symbol": symbol,
                    "interval": "5m",
                    "limit": 60,
                }
            )

            closes = [
                float(candle[4])
                for candle in candles
            ]

            highs = [
                float(candle[2])
                for candle in candles
            ]

            lows = [
                float(candle[3])
                for candle in candles
            ]

            ema9 = calculate_ema(closes, 9)
            ema21 = calculate_ema(closes, 21)
            rsi = calculate_rsi(closes)

            support = min(lows[-20:])
            resistance = max(highs[-20:])

            if ema9 is None or ema21 is None or rsi is None:
                direction = "بيانات غير كافية"
            elif ema9 > ema21 and price > ema9 and rsi < 70:
                direction = "ميل صاعد قصير المدى 📈"
            elif ema9 < ema21 and price < ema9 and rsi > 30:
                direction = "ميل هابط قصير المدى 📉"
            else:
                direction = "محايد / تذبذب ↔️"

            lines.append(
                f"🪙 {name} ({symbol})\n"
                f"السعر: {price:.10g} USDT\n"
                f"الاتجاه: {direction}\n"
                f"RSI: {rsi:.2f}\n"
                f"EMA 9: {ema9:.10g}\n"
                f"EMA 21: {ema21:.10g}\n"
                f"الدعم التقريبي: {support:.10g}\n"
                f"المقاومة التقريبية: {resistance:.10g}\n"
            )

            successful += 1

        except requests.HTTPError as error:

            status = (
                error.response.status_code
                if error.response is not None
                else "Unknown"
            )

            lines.append(
                f"🪙 {name}: الزوج غير متاح أو رفض المصدر الطلب "
                f"(HTTP {status})\n"
            )

        except Exception as error:

            lines.append(
                f"🪙 {name}: تعذر جلب البيانات "
                f"({type(error).__name__})\n"
            )

    lines.append(
        f"العملات التي تم جلب بياناتها: "
        f"{successful}/{len(COINS)}"
    )

    lines.append(
        "\n⚠️ هذه مؤشرات فنية احتمالية وليست توصية تداول."
    )

    lines.append(
        "⚠️ البوت لا ينفذ أي عمليات شراء أو بيع."
    )

    return "\n".join(lines)


# =========================
# NEWS FUNCTIONS
# =========================

def clean_text(value):

    value = html.unescape(
        re.sub(r"<[^>]+>", " ", value or "")
    )

    return re.sub(r"\s+", " ", value).strip()


def get_publish_date(item):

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

            return datetime.fromisoformat(
                raw.replace("Z", "+00:00")
            ).astimezone(timezone.utc)

        except Exception:

            return None


def news_report():

    now = datetime.now(timezone.utc)

    found = []

    for feed_url in RSS_FEEDS:

        try:

            feed = feedparser.parse(feed_url)

            for item in feed.entries[:30]:

                title = clean_text(
                    item.get("title", "")
                )

                summary = clean_text(
                    item.get("summary", "")
                )

                link = item.get("link", "")

                published = get_publish_date(item)

                if published:

                    age = now - published

                    if (
                        age > timedelta(minutes=30)
                        or age < timedelta(minutes=-5)
                    ):
                        continue

                content = (
                    title + " " + summary
                ).lower()

                matched = [
                    word
                    for word in KEYWORDS
                    if word in content
                ]

                if title and matched:

                    found.append({
                        "score": len(matched),
                        "date": published,
                        "title": title,
                        "summary": summary,
                        "link": link,
                        "matched": matched[:5],
                    })

        except Exception:
            continue

    unique = {}

    for item in found:

        key = item["link"] or item["title"]

        unique[key] = item

    found = sorted(
        unique.values(),
        key=lambda item: (
            item["score"],
            item["date"] or datetime.min.replace(
                tzinfo=timezone.utc
            )
        ),
        reverse=True,
    )[:5]

    if not found:

        return (
            "📰 لا توجد أخبار جديدة مطابقة "
            "لفلتر الأهمية خلال آخر 30 دقيقة."
        )

    blocks = []

    for item in found:

        published = item["date"]

        if published:

            stamp = published.strftime(
                "%Y-%m-%d %H:%M UTC"
            )

        else:

            stamp = "وقت النشر غير متاح"

        priority = (
            "مرتفعة"
            if item["score"] >= 3
            else "متوسطة"
        )

        block = (
            f"🚨 أولوية {priority}\n"
            f"{item['title']}\n"
            f"وقت النشر: {stamp}\n"
            f"الملخص: "
            f"{(item['summary'] or 'لا يوجد ملخص')[:300]}\n"
            f"الكلمات المرتبطة: "
            f"{', '.join(item['matched'])}\n"
            f"المصدر: {item['link']}"
        )

        blocks.append(block)

    return (
        "📰 أخبار العملات الرقمية\n\n"
        + "\n\n────────────\n\n".join(blocks)
    )


# =========================
# MAIN
# =========================

def main():

    print("Starting Crypto Monitor...", flush=True)

    if not TOKEN or not CHAT_ID:
        raise RuntimeError("Telegram secrets are missing.")

    print("Telegram settings OK", flush=True)

    print("Fetching market data...", flush=True)
    market = market_report()
    print("Market report completed.", flush=True)

    print("Fetching news...", flush=True)
    news = news_report()
    print("News report completed.", flush=True)

    message = market + "\n\n" + news

    print("Sending Telegram message...", flush=True)
    send_telegram(message)

    print("Telegram message sent successfully.", flush=True)
    print("Bot finished successfully.", flush=True)


if __name__ == "__main__":
    main()
