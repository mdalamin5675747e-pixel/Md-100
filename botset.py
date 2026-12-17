"""বটের সব সেটিং এক জায়গায়: তালিকা (রেজিস্ট্রি), ডাটাবেসে সেভ, মান যাচাই ও চালু বটে প্রয়োগ।

- মেনু (menu_settings.py) এই তালিকা থেকেই বোতাম বানায়; নতুন সেটিং যোগ করতে শুধু এখানে একটি লাইন যোগ করুন।
- মান ডাটাবেসের settings টেবিলে থাকে, তাই /backup ও /restore-এ ঢোকে।
- .env-এর মান হলো ডিফল্ট; মেনুতে বদলালে মেনুর মানই চলে (রিস্টার্টের পরেও)।
- aiogram লাগে না, তাই সহজে টেস্ট হয়।
"""
import importlib
import os
import re
import sys
from dataclasses import dataclass

from config import config
from filters import parse_chat
from db import get_setting, set_setting

ON, OFF = "1", "0"

# টেলিগ্রামের বিনামূল্যের রিঅ্যাকশন (Bot API-র তালিকা)। এর বাইরের ইমোজি দিলে টেলিগ্রাম ফেরত দেয়।
ALLOWED_REACTIONS = (
    "👍", "👎", "❤", "🔥", "🥰", "👏", "😁", "🤔", "🤯", "😱", "🤬", "😢", "🎉", "🤩", "🤮", "💩",
    "🙏", "👌", "🕊", "🤡", "🥱", "🥴", "😍", "🐳", "❤‍🔥", "🌚", "🌭", "💯", "🤣", "⚡", "🍌", "🏆",
    "💔", "🤨", "😐", "🍓", "🍾", "💋", "🖕", "😈", "😴", "😭", "🤓", "👻", "👨‍💻", "👀", "🎃", "🙈",
    "😇", "😨", "🤝", "✍", "🤗", "🫡", "🎅", "🎄", "☃", "💅", "🤪", "🗿", "🆒", "💘", "🙉", "🦄",
    "😘", "💊", "🙊", "😎", "👾", "🤷‍♂", "🤷", "🤷‍♀", "😡",
)
DEFAULT_REACTIONS = "👍 ❤ 🔥 🥰 👏 😍 🎉 💯"
_VS16 = "\ufe0f"
_CANON = {e.replace(_VS16, ""): e for e in ALLOWED_REACTIONS}


@dataclass(frozen=True)
class Setting:
    key: str
    section: str
    label: str
    kind: str                      # bool | int | float | text | choice
    default: str = ""
    lo: float = 0
    hi: float = 0
    choices: tuple = ()            # choice: ((মান, লেখা), ...)
    target: tuple = ()             # চালু বটে প্রয়োগের জায়গা (নিচে apply দেখুন)
    help: str = ""
    secret: bool = False           # মেনুতে মান আংশিক দেখায়


def _b(flag: bool) -> str:
    return ON if flag else OFF


def _env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


SECTIONS = (
    ("promo", "🔁 প্রিসেট অটো-পোস্ট"),
    ("react", "😍 রিঅ্যাকশন"),
    ("reply", "💬 উত্তর (গ্রুপ/কমেন্ট/ইনবক্স)"),
    ("footer", "🔖 ফুটার"),
    ("mod", "🛡 মডারেশন"),
    ("shop", "🛒 শপ ও পেমেন্ট"),
    ("ai", "🤖 এআই"),
    ("content", "❓ FAQ ও কন্টেন্ট"),
    ("data", "📊 রিপোর্ট ও ডেটা"),
    ("post", "📝 পোস্ট ও শিডিউল"),
    ("targets", "🔗 গ্রুপ ও চ্যানেল ম্যানেজার"),
    ("system", "🧩 চ্যানেল, লিংক ও সিস্টেম"),
)

SETTINGS = (
    # ---- প্রিসেট অটো-পোস্ট (promo.py নিজেই এই কীগুলো পড়ে) ----
    Setting("promo_on", "promo", "অটো-পোস্ট", "bool", ON),
    Setting("promo_minutes", "promo", "কত মিনিট পর পর", "int", str(config.promo_minutes), 2, 1440),
    Setting("promo_target", "promo", "কোথায় যাবে", "choice", "both",
            choices=(("channel", "শুধু চ্যানেল"), ("group", "শুধু গ্রুপ"), ("both", "চ্যানেল+গ্রুপ"))),
    Setting("promo_mode", "promo", "পোস্ট কে বানাবে", "choice", "ai",
            choices=(("ai", "AI নিজে"), ("pool", "তৈরি তালিকা"))),
    Setting("group_id", "promo", "গ্রুপের আইডি/@নাম", "text", "",
            help="গ্রুপের আইডি (-100...) বা @ইউজারনেম। ফাঁকা রাখলে .env-এর GROUP_ID চলে।"),
    # ---- রিঅ্যাকশন ----
    Setting("react_posts_on", "react", "বটের নিজের পোস্টে রিঅ্যাক্ট", "bool", ON,
            help="অটো-পোস্ট, /post, শিডিউল — বট যা পাঠায় তাতে নিজেই ইমোজি দেয়।"),
    Setting("react_channel_on", "react", "চ্যানেলের অন্য পোস্টে রিঅ্যাক্ট", "bool", ON,
            help="আপনি নিজে চ্যানেলে পোস্ট করলেও বট রিঅ্যাক্ট দেবে (বট চ্যানেলের অ্যাডমিন হতে হবে)।"),
    Setting("react_group_on", "react", "গ্রুপ সদস্যদের মেসেজে রিঅ্যাক্ট", "bool", ON),
    Setting("react_comments_on", "react", "চ্যানেলের কমেন্টে রিঅ্যাক্ট", "bool", ON),
    Setting("react_percent", "react", "সদস্যদের মেসেজে কত % বার রিঅ্যাক্ট", "int", "100", 0, 100,
            help="১০০ = প্রতিটি মেসেজে। কম দিলে কিছু মেসেজে দেবে না।"),
    Setting("react_emojis", "react", "রিঅ্যাকশনের ইমোজি", "text", DEFAULT_REACTIONS,
            help="স্পেস দিয়ে লিখুন; প্রতিবার এখান থেকে একটি এলোমেলো বসবে। শুধু টেলিগ্রামের অনুমোদিত ইমোজি চলে।"),
    # ---- উত্তর ----
    Setting("reply_group_on", "reply", "গ্রুপে সদস্যদের উত্তর", "bool", ON),
    Setting("reply_comments_on", "reply", "চ্যানেলের কমেন্টে উত্তর", "bool", ON,
            help="চ্যানেলে সরাসরি কেউ লিখতে পারে না; কমেন্ট আসে চ্যানেলের ডিসকাশন গ্রুপে।"),
    Setting("reply_private_on", "reply", "বটের ইনবক্সে উত্তর", "bool", ON),
    Setting("emoji_reply_on", "reply", "কেউ ইমোজি/স্টিকার দিলে বটও ইমোজি দেবে", "bool", ON,
            help="শুধু ইমোজি বা স্টিকার পাঠালে বট একটি ইমোজি পাঠায় (গ্রুপ, কমেন্ট ও ইনবক্সে; উপরের সংশ্লিষ্ট সুইচ চালু থাকলে)।"),
    Setting("reply_mode", "reply", "কোন মেসেজে উত্তর দেবে", "choice", "all",
            choices=(("all", "সব মেসেজে"), ("question", "শুধু প্রশ্নে"), ("mention", "ট্যাগ/রিপ্লাইয়ে"))),
    Setting("reply_cooldown", "reply", "একজনকে আবার উত্তরের বিরতি (সেকেন্ড)", "int", "10", 0, 3600),
    # ---- ফুটার (footer.py নিজেই পড়ে) ----
    Setting("footer_on", "footer", "পোস্টের নিচে ফুটার", "bool", ON),
    Setting("footer_text", "footer", "ফুটারের লেখা", "text", config.footer, help="সর্বোচ্চ ৩০০ অক্ষর।"),
    # ---- মডারেশন ----
    Setting("delete_service", "mod", "join/leave মেসেজ মোছা", "bool", _b(config.delete_service)),
    Setting("captcha_on", "mod", "নতুন সদস্যের ক্যাপচা", "bool", ON),
    Setting("mute_after", "mod", "কত সতর্কতায় মিউট", "int", str(config.mute_after), 1, 50,
            target=("config", "mute_after")),
    Setting("ban_after", "mod", "কত সতর্কতায় ব্যান", "int", str(config.ban_after), 2, 100,
            target=("config", "ban_after")),
    Setting("mute_minutes", "mod", "মিউটের সময় (মিনিট)", "int", str(config.mute_minutes), 1, 100000,
            target=("config", "mute_minutes")),
    Setting("allowed_domains", "mod", "অনুমোদিত লিংকের ডোমেইন", "text", ",".join(config.allowed_domains),
            target=("config", "allowed_domains"), help="কমা দিয়ে, যেমন: youtube.com,t.me"),
    # ---- শপ ও পেমেন্ট ----
    Setting("admin_whatsapp", "shop", "অ্যাডমিনের WhatsApp নম্বর", "text", _env("ADMIN_WHATSAPP", "01752734229"),
            target=("whatsapp",)),
    Setting("bkash_number", "shop", "bKash নম্বর", "text", _env("BKASH_NUMBER", "01752734229"),
            target=("payment", "bkash")),
    Setting("nagad_number", "shop", "Nagad নম্বর", "text", _env("NAGAD_NUMBER", "01752734229"),
            target=("payment", "nagad")),
    Setting("protect_files", "shop", "ফাইল ফরওয়ার্ড/সেভ আটকানো", "bool", _b(_env("PROTECT_FILES") == "1"),
            target=("protect",)),
    Setting("max_pending", "shop", "সর্বোচ্চ অপেক্ষমাণ অর্ডার (একজনের)", "int", _env("MAX_PENDING_ORDERS", "3"), 1, 100,
            target=("module", "order_rules", "MAX_PENDING")),
    Setting("expire_hours", "shop", "অর্ডারের মেয়াদ (ঘণ্টা)", "int", _env("ORDER_EXPIRE_HOURS", "24"), 1, 720,
            target=("module", "order_rules", "EXPIRE_HOURS")),
    Setting("point_value", "shop", "১ পয়েন্ট = কত টাকা", "float", _env("POINT_VALUE", "1"), 0, 1000,
            target=("module", "order_rules", "POINT_VALUE")),
    Setting("pw_limit", "shop", "পাসওয়ার্ড আবার নেওয়ার সীমা (বার)", "int", _env("PASSWORD_REQUEST_LIMIT", "3"), 1, 50,
            target=("module", "pw_request", "LIMIT")),
    Setting("pw_hours", "shop", "পাসওয়ার্ড আবার নেওয়ার সময় (ঘণ্টা)", "int", _env("PASSWORD_REQUEST_HOURS", "24"), 1, 720,
            target=("module", "pw_request", "WINDOW_HOURS")),
    Setting("pw_delete_seconds", "shop", "পাসওয়ার্ড-মেসেজ কত সেকেন্ডে মুছবে", "int", _env("PASSWORD_DELETE_SECONDS", "120"),
            10, 86400, target=("module", "pw_cleanup", "TTL_SECONDS")),
    # ---- এআই ও সীমা ----
    Setting("ai_limit", "ai", "একজনের দৈনিক এআই প্রশ্ন", "int", str(config.ai_limit), 1, 100000,
            target=("config", "ai_limit")),
    Setting("feedback_daily", "ai", "একজনের দৈনিক মতামত", "int", str(config.feedback_daily), 1, 1000,
            target=("config", "feedback_daily")),
    # ---- চ্যানেল, লিংক ও সিস্টেম ----
    Setting("channel_id", "system", "চ্যানেলের আইডি/@নাম", "text",
            _env("CHANNEL_ID", "@alamineditz123"), target=("config", "channel_id"),
            help="ডিফল্টে ফেরাতে - লিখুন।"),
    Setting("log_channel_id", "system", "লগ চ্যানেল", "text", _env("LOG_CHANNEL_ID"),
            target=("config", "log_channel_id"), help="ফাঁকা থাকলে লগ আপনার ইনবক্সে আসে।"),
    Setting("group_link", "system", "গ্রুপ বোতামের লিংক", "text", _env("TELEGRAM_GROUP_LINK"),
            target=("env", "TELEGRAM_GROUP_LINK"), help="ফাঁকা থাকলে বট নিজে খোঁজে।"),
    Setting("channel_link", "system", "চ্যানেল বোতামের লিংক", "text", _env("TELEGRAM_CHANNEL_LINK"),
            target=("env", "TELEGRAM_CHANNEL_LINK"), help="ফাঁকা থাকলে বট নিজে খোঁজে।"),
    Setting("gemini_model", "system", "AI মডেলের নাম", "text", _env("GEMINI_MODEL", "gemini-3.5-flash-lite"),
            target=("env", "GEMINI_MODEL"), help="ডিফল্টে ফেরাতে - লিখুন।"),
    # ---- রিপোর্ট ----
    Setting("report_hour", "data", "দৈনিক রিপোর্ট/ব্যাকআপের ঘণ্টা (০–২৩)", "int", str(config.report_hour), 0, 23,
            target=("config", "report_hour")),
)

BY_KEY = {s.key: s for s in SETTINGS}


# ---------------------------------------------------------------- পড়া/লেখা

def get(key: str) -> str:
    item = BY_KEY[key]
    value = get_setting(key)
    return item.default if value is None else value


def get_bool(key: str) -> bool:
    return get(key) == ON


def get_int(key: str) -> int:
    try:
        return int(float(get(key)))
    except ValueError:
        return int(float(BY_KEY[key].default or 0))


def emojis() -> list:
    """সেভ করা রিঅ্যাকশন-ইমোজির বৈধ তালিকা; ফাঁকা হলে ডিফল্ট।"""
    found = parse_emojis(get("react_emojis"))[0] or parse_emojis(DEFAULT_REACTIONS)[0]
    return found


def parse_emojis(raw: str):
    """(বৈধ তালিকা, বাদ পড়া টুকরো)। টেলিগ্রামের অনুমোদিত তালিকার বাইরেরগুলো বাদ।"""
    good, bad = [], []
    for token in re.split(r"[\s,]+", (raw or "").strip()):
        if not token:
            continue
        canon = _CANON.get(token.replace(_VS16, ""))
        if canon:
            if canon not in good:
                good.append(canon)
        else:
            bad.append(token)
    return good, bad


def parse(item: Setting, raw: str):
    """(ঠিক?, সেভ করার মান, ত্রুটির বার্তা)। বাংলা সংখ্যাও চলে।"""
    raw = (raw or "").strip()
    if item.kind == "bool":
        v = raw.lower()
        if v in ("1", "on", "চালু", "true"):
            return True, ON, ""
        if v in ("0", "off", "বন্ধ", "false"):
            return True, OFF, ""
        return False, "", "চালু বা বন্ধ লিখুন।"
    if item.kind in ("int", "float"):
        raw = raw.translate(str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789"))
        try:
            num = int(raw) if item.kind == "int" else float(raw)
        except ValueError:
            return False, "", "শুধু সংখ্যা লিখুন।"
        if not item.lo <= num <= item.hi:
            return False, "", f"{item.lo:g} থেকে {item.hi:g}-এর মধ্যে লিখুন।"
        return True, str(num), ""
    if item.kind == "choice":
        if raw in dict(item.choices):
            return True, raw, ""
        return False, "", "তালিকার একটি বেছে নিন।"
    # text
    if item.key == "react_emojis":
        good, bad = parse_emojis(raw)
        if not good:
            return False, "", "একটিও অনুমোদিত ইমোজি পাওয়া যায়নি। যেমন: 👍 ❤ 🔥 🥰 👏"
        return True, " ".join(good), (f"বাদ গেছে (টেলিগ্রাম অনুমোদন করে না): {' '.join(bad)}" if bad else "")
    if item.key == "footer_text" and len(raw) > 300:
        return False, "", "ফুটার সর্বোচ্চ ৩০০ অক্ষর।"
    if item.key == "group_id":
        if raw in ("", "-"):
            return True, "", ""
        if not (re.fullmatch(r"-?\d+", raw) or re.fullmatch(r"@\w{4,}", raw)):
            return False, "", "-100... আইডি বা @ইউজারনেম লিখুন (ফাঁকা করতে - লিখুন)।"
        return True, raw, ""
    if item.key in ("channel_id", "log_channel_id"):
        if raw in ("", "-"):
            return True, item.default if item.key == "channel_id" else "", ""
        if not (re.fullmatch(r"-?\d+", raw) or re.fullmatch(r"@\w{4,}", raw)):
            return False, "", "-100... আইডি বা @ইউজারনেম লিখুন।"
        return True, raw, ""
    if item.key in ("group_link", "channel_link"):
        if raw in ("", "-"):
            return True, "", ""
        if not re.fullmatch(r"https://\S+", raw):
            return False, "", "https:// দিয়ে শুরু হওয়া লিংক দিন (মুছতে - লিখুন)।"
        return True, raw, ""
    if item.key == "gemini_model":
        if raw in ("", "-"):
            return True, item.default, ""
        if not re.fullmatch(r"[A-Za-z0-9._-]{3,80}", raw):
            return False, "", "মডেলের নামে ফাঁকা জায়গা থাকবে না।"
        return True, raw, ""
    if item.key in ("admin_whatsapp", "bkash_number", "nagad_number"):
        digits = re.sub(r"\D", "", raw)
        if raw in ("-",):
            return True, "", ""
        if not 10 <= len(digits) <= 15:
            return False, "", "সঠিক নম্বর লিখুন, যেমন 017XXXXXXXX।"
        return True, digits, ""
    if item.key == "allowed_domains":
        domains = [d.strip().lower() for d in raw.split(",") if d.strip()] if raw != "-" else []
        return True, ",".join(domains), ""
    if raw == "-":
        return True, "", ""  # ফাঁকা করা
    if len(raw) > 1000:
        return False, "", "লেখা খুব বড়।"
    return True, raw, ""


def save(key: str, value: str):
    """সেভ করে চালু বটে প্রয়োগ করে।"""
    set_setting(key, value)
    apply(BY_KEY[key])


def display(item: Setting) -> str:
    value = get(item.key)
    if item.kind == "bool":
        return "চালু" if value == ON else "বন্ধ"
    if item.kind == "choice":
        return dict(item.choices).get(value, value)
    if item.key == "react_emojis":
        return value or "—"
    if not value:
        return "ফাঁকা"
    return value if len(value) <= 30 else value[:27] + "…"


# ---------------------------------------------------------------- প্রয়োগ

def _convert(item: Setting, value: str):
    if item.kind == "int":
        return int(float(value))
    if item.kind == "float":
        return float(value)
    return value


def apply(item: Setting):
    """সেভ করা মান চালু বটের কনফিগ/মডিউলে বসায়, যাতে রিস্টার্ট ছাড়াই কাজ করে।"""
    if not item.target:
        return  # মডিউল নিজেই get()/get_setting() দিয়ে পড়ে
    value = get(item.key)
    kind = item.target[0]
    try:
        if kind == "config":
            attr = item.target[1]
            if attr == "allowed_domains":
                data = tuple(d.strip().lower() for d in value.split(",") if d.strip())
            elif attr in ("channel_id", "log_channel_id"):
                data = parse_chat(value)
            else:
                data = _convert(item, value)
            object.__setattr__(config, attr, data)  # config frozen, তাই এভাবে
        elif kind == "env":  # মডিউলগুলো কাজের সময় env পড়ে
            os.environ[item.target[1]] = value
        elif kind == "module":
            _, mod, attr = item.target
            module = sys.modules.get(mod) or importlib.import_module(mod)
            setattr(module, attr, _convert(item, value))
        elif kind == "whatsapp":
            _apply_whatsapp(value)
        elif kind == "payment":
            commerce = sys.modules.get("commerce")
            if commerce is not None and value:
                commerce.PAYMENT_NUMBERS[item.target[1]] = value
        elif kind == "protect":
            commerce = sys.modules.get("commerce")
            if commerce is not None:
                commerce.PROTECT_FILES = value == ON
    except Exception:  # একটি মডিউল না থাকলে বাকিগুলো থামবে না
        import logging
        logging.exception("সেটিং প্রয়োগ হয়নি: %s", item.key)


def _apply_whatsapp(value: str):
    os.environ["ADMIN_WHATSAPP"] = value  # catalog.py ও post_buttons.py কলের সময় env পড়ে
    brain = sys.modules.get("ai_brain")
    if brain is not None:
        brain.ADMIN_WHATSAPP = value
    commerce = sys.modules.get("commerce")
    if commerce is not None:
        number = re.sub(r"\D", "", value)
        if number.startswith("0"):
            number = "88" + number[1:]
        commerce.WA_NUMBER = number
        commerce.WA_LINK = f"https://wa.me/{number}" if number else ""


def apply_all():
    """বট চালুর সময় ও /restore-এর পরে: মেনুতে বদলানো সব মান আবার বসায়।"""
    for item in SETTINGS:
        if item.target and get_setting(item.key) is not None:
            apply(item)
