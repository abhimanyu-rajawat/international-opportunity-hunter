
import os
import re
import html
import sqlite3
import requests
import feedparser

from datetime import datetime, date, timedelta
from dateutil import parser as date_parser

DB = "opportunities.db"

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

FEEDS = [
    x.strip()
    for x in os.environ.get("RSS_FEEDS", "").splitlines()
    if x.strip()
]

CATEGORIES = {
    "Hackathon": ["hackathon", "coding challenge"],
    "AI & ML": ["artificial intelligence", "machine learning", "ai challenge"],
    "Innovation": ["innovation challenge", "innovative solution"],
    "Business & Startup": ["startup competition", "business challenge"],
    "Science & Research": ["research competition", "science competition"],
    "Environment": ["climate challenge", "environment competition"],
    "Essay & Writing": ["essay competition", "writing contest"],
    "Design": ["design competition", "creative challenge"],
    "Olympiad": ["olympiad", "programming contest"],
    "International Events": ["fully funded", "travel grant"]
}

FREE_WORDS = [
    "free entry", "free registration", "no entry fee",
    "free to participate", "no participation fee",
    "free participation", "registration is free"
]

REWARD_WORDS = [
    "cash prize", "prize money", "laptop", "tablet",
    "gadget", "scholarship", "grant", "award",
    "funded travel", "fully funded", "prizes"
]

EXCLUDE_WORDS = [
    "job vacancy", "paid course", "internship fee"
]

def telegram(message):
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"

    response = requests.post(
        url,
        data={
            "chat_id": CHAT_ID,
            "text": message,
            "parse_mode": "HTML",
            "disable_web_page_preview": True
        },
        timeout=20
    )
    response.raise_for_status()


def setup():
    con = sqlite3.connect(DB)

    con.execute("""
        CREATE TABLE IF NOT EXISTS opportunities (
            url TEXT PRIMARY KEY,
            title TEXT,
            deadline TEXT,
            notified INTEGER DEFAULT 0,
            reminders TEXT DEFAULT ''
        )
    """)

    con.commit()
    return con


def category(text):
    text = text.lower()

    for name, words in CATEGORIES.items():
        if any(word in text for word in words):
            return name

    return "General Competition"


def find_deadline(text):
    patterns = [
        r"\b\d{1,2}\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+20\d{2}\b",
        r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+20\d{2}\b",
        r"\b20\d{2}-\d{2}-\d{2}\b"
    ]

    for pattern in patterns:
        matches = re.findall(pattern, text, re.I)

        for value in matches:
            try:
                return date_parser.parse(
                    value, dayfirst=True
                ).date()
            except (ValueError, OverflowError):
                pass

    return None


def eligibility(text):
    t = text.lower()

    if any(x in t for x in EXCLUDE_WORDS):
        return "Review required"

    if any(x in t for x in [
        "indian students only",
        "students from india",
        "open to all nationalities",
        "worldwide students",
        "international students"
    ]):
        return "Potentially eligible"

    if any(x in t for x in [
        "us citizens only", "uk citizens only",
        "eu residents only", "us residents only"
    ]):
        return "Likely not eligible"

    if "students only" in t or "college students" in t:
        return "Potentially eligible"

    return "Needs verification"


def check_free(text):
    t = text.lower()

    free = any(x in t for x in FREE_WORDS)

    reward = any(x in t for x in REWARD_WORDS)

    fee_mentioned = any(x in t for x in [
        "entry fee", "registration fee",
        "participation fee"
    ])

    # Accept free competitions or competitions
    # mentioning a prize/reward.
    if free:
        return True

    if reward and not fee_mentioned:
        return True

    return False


def scan():
    con = setup()
    today = date.today()

    for feed_url in FEEDS:
        try:
            feed = feedparser.parse(feed_url)
        except Exception as e:
            print("Feed error:", e)
            continue

        for entry in feed.entries:
            title = entry.get("title", "Untitled")
            link = entry.get("link", "")
            summary = entry.get("summary", "")
            content = title + " " + summary

            if not link:
                continue

            if not check_free(content):
                continue

            reward = any(
                word in content.lower()
                for word in REWARD_WORDS
            )

            deadline = find_deadline(content)
            status = eligibility(content)
            kind = category(content)

            if status == "Likely not eligible":
                continue

            if deadline and deadline < today:
                continue

            cur = con.execute(
                "SELECT url FROM opportunities WHERE url=?",
                (link,)
            )

            if cur.fetchone():
                continue

            deadline_text = (
                deadline.strftime("%d %B %Y")
                if deadline else "Not found - verify officially"
            )

            message = (
                "🌍 <b>NEW INTERNATIONAL OPPORTUNITY</b>\n\n"
                f"🏆 <b>{html.escape(title)}</b>\n"
                f"📂 Category: {html.escape(kind)}\n"
                f"🇮🇳 Eligibility: {html.escape(status)}\n"
                "💰 Fee: Free indicated in source; verify official rules\n"
                f"🎁 Reward: {'Prize/reward mentioned' if reward else 'Not confirmed'}\n"
                f"📅 Last date: {deadline_text}\n\n"
                f"🔗 <a href='{html.escape(link, quote=True)}'>Official/source link</a>\n\n"
                "⚠️ Verify age, nationality, education, fees and deadline "
                "on the official competition website before applying."
            )

            telegram(message)

            con.execute(
                """INSERT OR IGNORE INTO opportunities
                (url, title, deadline, notified, reminders)
                VALUES (?, ?, ?, 1, '')""",
                (
                    link,
                    title,
                    deadline.isoformat() if deadline else None
                )
            )

            con.commit()

    # Deadline reminders
    rows = con.execute(
        """SELECT url, title, deadline, reminders
        FROM opportunities
        WHERE deadline IS NOT NULL"""
    ).fetchall()

    for link, title, deadline, reminders in rows:
        try:
            last_date = date.fromisoformat(deadline)
        except ValueError:
            continue

        days = (last_date - today).days

        if days not in [7, 3, 1, 0]:
            continue

        sent = set(filter(None, (reminders or "").split(",")))

        if str(days) in sent:
            continue

        label = (
            "TODAY IS THE LAST DATE!"
            if days == 0 else f"{days} DAYS LEFT!"
        )

        telegram(
            "⏰ <b>DEADLINE REMINDER</b>\n\n"
            f"🏆 {html.escape(title)}\n"
            f"📅 Deadline: {deadline}\n"
            f"⚡ {label}\n"
            f"🔗 <a href='{html.escape(link, quote=True)}'>Apply / Check</a>"
        )

        sent.add(str(days))

        con.execute(
            "UPDATE opportunities SET reminders=? WHERE url=?",
            (",".join(sorted(sent)), link)
        )

        con.commit()

    con.close()


if __name__ == "__main__":
    scan()
