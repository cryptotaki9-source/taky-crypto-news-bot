import os
import json
import re
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

PRICE_LIMIT = 5.0

COINS = {
    "BNB": ["BNB"],
    "EVAA": ["EVAA"],
    "XRP": ["XRP", "RIPPLE"],
    "ETH": ["ETH", "ETHEREUM"],
    "PROM": ["PROM", "PROM NETWORK"]
}

NEWS_FEEDS = [
    "https://www.coindesk.com/arc/outboundfeeds/rss/",
    "https://cointelegraph.com/rss",
    "https://decrypt.co/feed"
]

STATE_FILE = "seen.json"


def telegram(message):
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    data = urllib.parse.urlencode({
        "chat_id": CHAT_ID,
        "text": message,
        "disable_web_page_preview": "true"
    }).encode()

    req = urllib.request.Request(url, data=data)
    urllib.request.urlopen(req, timeout=20)


def load_state():
    try:
        with open(STATE_FILE, "r") as f:
            return json.load(f)
    except Exception:
        return {"news": [], "price_alerts": {}}


def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f)


def get_news(state):
    seen = set(state["news"])

    for feed in NEWS_FEEDS:
        try:
            req = urllib.request.Request(
                feed,
                headers={"User-Agent": "TAKY-CRYPTO-BOT/1.0"}
            )

            with urllib.request.urlopen(req, timeout=20) as response:
                root = ET.fromstring(response.read())

            for item in root.findall(".//item")[:20]:
                title = item.findtext("title", "")
                link = item.findtext("link", "")
                guid = item.findtext("guid", link)

                if not title or guid in seen:
                    continue

                for coin, aliases in COINS.items():
                    if any(
                        re.search(r"(?<![A-Z0-9])" + re.escape(word) +
                                  r"(?![A-Z0-9])", title.upper())
                        for word in aliases
                    ):
                        telegram(
                            f"📰 TAKY CRYPTO NEWS\n\n"
                            f"🪙 العملة: {coin}\n"
                            f"📌 الخبر: {title}\n\n"
                            f"🔗 {link}"
                        )
                        break

                seen.add(guid)

        except Exception as e:
            print("News error:", e)

    state["news"] = list(seen)[-300:]


def get_prices(state):
    for coin in COINS:
        symbol = coin + "USDT"
        url = (
            "https://api.binance.com/api/v3/ticker/24hr?symbol="
            + symbol
        )

        try:
            with urllib.request.urlopen(url, timeout=20) as response:
                ticker = json.loads(response.read())

            change = float(ticker["priceChangePercent"])
            price = float(ticker["lastPrice"])

            alerts = state["price_alerts"]
            active = alerts.get(coin, False)
            crossed = abs(change) >= PRICE_LIMIT

            if crossed and not active:
                direction = "📈 ارتفاع" if change > 0 else "📉 انخفاض"

                telegram(
                    f"🚨 تنبيه حركة سعر\n\n"
                    f"🪙 {coin}\n"
                    f"{direction}: {change:.2f}%\n"
                    f"💵 السعر: {price}\n"
                    f"📊 التغير خلال 24 ساعة"
                )

            alerts[coin] = crossed

        except Exception as e:
            print(f"Price error {coin}:", e)


def main():
    state = load_state()
    get_news(state)
    get_prices(state)
    save_state(state)


if __name__ == "__main__":
    main()
