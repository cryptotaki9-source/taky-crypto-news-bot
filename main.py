# -*- coding: utf-8 -*-
import os
import re
import html
import requests
import feedparser
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()

SYMBOLS = ["BTCUSDT", "XRPUSDT", "PROMUSDT", "BNBUSDT", "ETHUSDT", "EVAAUSDT"]
BASE = "https://fapi.binance.com"
TG = f"https://api.telegram.org/bot{TOKEN}"

RSS = [
    "https://www.coindesk.com/arc/outboundfeeds/rss/",
    "https://cointelegraph.com/rss",
    "https://decrypt.co/feed",
]

KEYWORDS = (
    "sec", "etf", "approval", "reject", "lawsuit", "court", "regulation",
    "ban", "hack", "exploit", "security", "breach", "stolen", "outage",
    "bankruptcy", "liquidation", "exchange", "listing", "delisting",
    "partnership", "acquisition", "launch", "upgrade", "mainnet", "fed",
    "federal reserve", "inflation", "interest rate", "bitcoin", "ethereum",
    "ripple", "xrp", "binance", "prom", "evaa"
)

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "CryptoNewsMonitor/1.0"})


def tg_send(message):
    if not TOKEN or not CHAT_ID:
        raise RuntimeError("Missing Telegram secrets")

    response = SESSION.post(
        f"{TG}/sendMessage",
        data={
            "chat_id": CHAT_ID,
            "text": message[:3900],
            "disable_web_page_preview": True
        },
        timeout=20,
    )
    response.raise_for_status()

    if not response.json().get("ok"):
        raise RuntimeError("Telegram API error")


def binance(path, params):
    r = SESSION.get(BASE + path, params=params, timeout=20)
    r.raise_for_status()
    return r.json()


def ema(values, period):
    if len(values) < period:
        return sum(values) / len(values)

    alpha = 2 / (period + 1)
    value = sum(values[:period]) / period

    for x in values[period:]:
        value = x * alpha + value * (1 - alpha)

    return value


def rsi(values, period=14):
    changes = [
        values[i] - values[i - 1]
        for i in range(1, len(values))
    ]

    recent = changes[-period:]
    gains = sum(max(x, 0) for x in recent) / period
    losses = sum(max(-x, 0) for x in recent) / period

    if losses == 0:
        return 100.0 if gains else 50.0

    rs = gains / losses
    return 100 - 100 / (1 + rs)


def market_report():
    lines = ["📊 متابعة أسعار Binance Futures"]

    for symbol in SYMBOLS:
        try:
            p = float(
                binance("/fapi/v1/ticker/price", {"symbol": symbol})["price"]
            )

            candles = binance("/fapi/v1/klines", {
                "symbol": symbol,
                "interval": "5m",
                "limit": 60
            })

            closes = [float(c[4]) for c in candles]
            highs = [float(c[2]) for c in candles]
            lows = [float(c[3]) for c in candles]

            e9 = ema(closes, 9)
            e21 = ema(closes, 21)
            strength = rsi(closes)

            support = min(lows[-20:])
            resistance = max(highs[-20:])

            if e9 > e21 and p > e9 and strength < 70:
                bias = "ميل صاعد قصير المدى"
            elif e9 < e21 and p < e9 and strength > 30:
                bias = "ميل هابط قصير المدى"
            else:
                bias = "محايد / متذبذب"

            lines.append(
                f"\n{symbol}: {p:.10g} USDT\n"
                f"الاتجاه: {bias}\n"
                f"RSI: {strength:.1f}\n"
                f"EMA9: {e9:.8g}\n"
                f"EMA21: {e21:.8g}\n"
                f"الدعم التقريبي: {support:.8g}\n"
                f"المقاومة التقريبية: {resistance:.8g}"
            )

        except Exception as exc:
            lines.append(
                f"\n{symbol}: تعذر جلب البيانات ({type(exc).__name__})"
            )

    lines.append(
        "\n⚠️ التحليل احتمالي وليس ضمانًا. "
        "البوت لا يفتح ولا يغلق أي صفقة."
    )

    return "\n".join(lines)


def clean(value):
    value = html.unescape(re.sub(r"<[^>]+>", " ", value or ""))
    return re.sub(r"\s+", " ", value).strip()


def published_at(entry):
    raw = entry.get("published") or entry.get("updated") or ""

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

    for url in RSS:
        try:
            feed = feedparser.parse(url)

            for item in feed.entries[:30]:
                title = clean(item.get("title", ""))
                summary = clean(
                    item.get("summary", item.get("description", ""))
                )
                link = item.get("link", "")
                dt = published_at(item)

                if dt and (
                    now - dt > timedelta(minutes=20)
                    or dt > now + timedelta(minutes=5)
                ):
                    continue

                text = (title + " " + summary).lower()
                hits = [
                    word for word in KEYWORDS
                    if word in text
                ]

                if title and hits:
                    found.append((
                        len(hits),
                        dt or datetime.min.replace(tzinfo=timezone.utc),
                        title,
                        summary,
                        link,
                        hits[:4]
                    ))

        except Exception:
            continue

    unique = {}

    for item in found:
        unique[item[4] or item[2]] = item

    found = sorted(
        unique.values(),
        key=lambda x: (x[0], x[1]),
        reverse=True
    )[:5]

    if not found:
        return "📰 لم يظهر خبر جديد يطابق فلتر الأهمية خلال آخر 20 دقيقة."

    blocks = []

    for score, dt, title, summary, link, hits in found:
        stamp = (
            dt.strftime("%Y-%m-%d %H:%M UTC")
            if dt.year > 1970
            else "وقت النشر غير متاح"
        )

        blocks.append(
            f"🚨 {'أولوية مرتفعة' if score >= 3 else 'أولوية متوسطة'}\n"
            f"{title}\n"
            f"وقت النشر: {stamp}\n"
            f"الملخص: {(summary or 'لا يوجد ملخص متاح')[:350]}\n"
            f"مرتبط بـ: {', '.join(hits)}\n"
            f"المصدر: {link}"
        )

    return "📰 أخبار كريبتو جديدة\n\n" + "\n\n──────────\n\n".join(blocks)


def main():
    if not TOKEN or not CHAT_ID:
        raise RuntimeError(
            "أضف TELEGRAM_BOT_TOKEN و TELEGRAM_CHAT_ID في GitHub Secrets."
        )

    message = market_report() + "\n\n" + news_report()
    tg_send(message)


if __name__ == "__main__":
    main()
