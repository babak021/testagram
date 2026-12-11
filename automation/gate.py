"""Follow gate (ManyChat "Condition: is following?").  Decision logic only; the caller does the I/O.

Instagram reveals the follow relationship only for people who have messaged the account, so a
first-time commenter is "unknown": we ask them to tap a confirm button (the tap is a message ->
consent), then re-check live. If Instagram still cannot answer, we fail OPEN (deliver) like every
tool does, rather than lock a real follower out.
"""
import random

DEFAULT_ASK = [
    "سلام {{name}} 👋 آماده‌ام برایت بفرستم. اول پیج را فالو کن، بعد روی دکمهٔ پایین بزن تا قفلش باز شود 🔓",
    "{{name}} جان، یک قدم مانده! پیج ما را فالو کن و بعد «فالو کردم» را بزن تا برایت ارسال شود ✨",
    "برای دریافتش فقط یک شرط هست: فالوِ پیج. فالو کردی؟ دکمهٔ پایین را بزن 👇",
    "سلام! این هدیه مخصوص دوستان پیج است. فالو کن و بعد روی دکمه بزن تا بفرستمش 🎁",
    "{{name}} عزیز، با فالو کردن پیج، لینک برایت باز می‌شود. بعد از فالو دکمهٔ پایین را بزن 💜",
]
DEFAULT_AGAIN = [
    "هنوز فالو نکردی یا اینستاگرام هنوز ثبتش نکرده 🙈 اول پیج را فالو کن، چند ثانیه صبر کن و دوباره بزن",
    "فالوت را ندیدم! یک بار به پروفایل برو، فالو کن و دوباره «فالو کردم» را بزن 🙏",
    "{{name}} جان هنوز نشانم نمی‌دهد. فالو را بزن، یک لحظه صبر کن و دوباره امتحان کن 💫",
    "یک‌کم تأخیر دارد! اگر فالو کردی ۱۰ ثانیه بعد دوباره دکمه را بزن ⏳",
    "هنوز فالو نشده. بعد از فالو دوباره دکمه را بزن تا فوری برایت بفرستم 🚀",
]
DEFAULT_PROFILE = "باز کردن پروفایل"
DEFAULT_BTN = "فالو کردم"
VERIFIED = "__follow_check__"


def pick(xs, fallback):
    xs = [x for x in (xs or []) if x and x.strip()]
    return random.choice(xs or fallback)


def decide(is_follower, tapped):
    """-> 'deliver' | 'ask' | 'again'.
    is_follower: True / False / None(unknown).  tapped: the contact pressed the confirm button.
    Known follower: deliver. Known non-follower: ask first time, 'again' after a tap.
    Unknown: ask first time; after a tap Instagram still can't tell -> fail open (deliver)."""
    if is_follower is True:
        return "deliver"
    if is_follower is False:
        return "again" if tapped else "ask"
    return "deliver" if tapped else "ask"


def is_tap(text, g):
    from .engine import norm
    t = (text or "").strip()
    return t == VERIFIED or norm(t) == norm((g or {}).get("i_followed") or DEFAULT_BTN)


def confirm_buttons(g, profile_url=""):
    b = []
    if profile_url:
        b.append({"title": (g.get("profile") or DEFAULT_PROFILE)[:20], "url": profile_url})
    b.append({"title": (g.get("i_followed") or DEFAULT_BTN)[:20], "payload": VERIFIED})
    return b
