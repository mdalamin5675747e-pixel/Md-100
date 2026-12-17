"""সেলস সহকারী। এআই উত্তর শুধু Google Gemini (GEMINI_API_KEY) দিয়ে হয়; key না থাকলে লোকাল উত্তর যায়।"""
import logging
import random
import time
import unicodedata
from datetime import datetime

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.exceptions import TelegramAPIError
from aiogram.types import Message, MessageReactionUpdated, ReactionTypeEmoji

import botset
import reactions
from ai_brain import get_ai_reply_async, get_reaction_reply
from config import config
from db import db

PRIORITY = 95
router = Router()


def use_quota(message: Message) -> bool:
    """দৈনিক সীমা কেবল স্প্যাম ঠেকানোর জন্য; এটি কোনো পেইড লিমিট নয়।"""
    uid = message.from_user.id
    day = f"{datetime.now(config.tz):%Y-%m-%d}"
    row = db.execute("SELECT n FROM ai_usage WHERE user_id=? AND day=?", (uid, day)).fetchone()
    if row and row[0] >= config.ai_limit:
        return False
    db.execute(
        "INSERT INTO ai_usage VALUES(?,?,1) ON CONFLICT(user_id,day) DO UPDATE SET n=n+1",
        (uid, day),
    )
    return True


async def reply_local(message: Message, question: str):
    try:
        await message.react([ReactionTypeEmoji(emoji="👍")])
    except TelegramAPIError as e:
        logging.warning("রিঅ্যাকশন দেওয়া যায়নি: %s", e)
    if not use_quota(message):
        return await message.reply("আজকের প্রশ্নের সীমা শেষ। আগামীকাল আবার প্রশ্ন করতে পারবেন।")
    try:
        answer = await get_ai_reply_async(message.chat.id, question, message.from_user.id if message.from_user else message.chat.id)
        if answer:
            await message.reply(answer[:4000])
    except Exception:
        logging.exception("Local sales assistant error")
        await message.reply("দুঃখিত, এই মুহূর্তে উত্তর দেওয়া যাচ্ছে না। পরে আবার চেষ্টা করুন।")


@router.message(Command("ask"))
async def ask(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("ব্যবহার: /ask আপনার প্রশ্ন")
    await reply_local(message, command.args)


def is_emoji_only(text: str) -> bool:
    """লেখায় শুধু ইমোজি (স্পেস/জোড়ার চিহ্নসহ), অন্তত একটি ইমোজি।"""
    seen = False
    for ch in text or "":
        cat = unicodedata.category(ch)
        if cat in ("So", "Sk"):
            seen = True
        elif not (ch.isspace() or ch in "\u200d\ufe0f\u20e3" or cat in ("Mn", "Cf", "Me")):
            return False
    return seen


def emoji_back() -> str:
    return random.choice(botset.emojis())


@router.message(F.chat.type == "private", F.text, ~F.text.startswith("/"))
async def chat(message: Message):
    if not botset.get_bool("reply_private_on"):  # মেনুতে বন্ধ থাকলে ইনবক্সে উত্তর নয়
        return
    if botset.get_bool("emoji_reply_on") and is_emoji_only(message.text):
        return await message.reply(emoji_back())
    await reply_local(message, message.text)


@router.message(F.chat.type == "private", F.sticker)
async def private_sticker(message: Message):
    if botset.get_bool("reply_private_on") and botset.get_bool("emoji_reply_on"):
        await message.reply(emoji_back())


# ---------------- গ্রুপ ও চ্যানেলের কমেন্টে সদস্যদের উত্তর ----------------
GROUPS = {"group", "supergroup"}
_last_reply: dict = {}  # (চ্যাট, ইউজার) -> সর্বশেষ উত্তরের সময়
GENERIC_PREFIX = "আমি Max। Lightroom preset সম্পর্কে"  # কিছু না বুঝলে লোকাল উত্তরের শুরু
_QUESTION_WORDS = (
    "কি ", "কী ", "কেন", "কিভাবে", "কীভাবে", "কত", "কোথায়", "কবে", "কখন", "কে ", "কার ", "কোন", "কয়",
    "দাম", "প্রাইস", "রেট", "লাগবে", "পাব", "যাবে", "আছে", "হবে", "পারব", "করব", "জানতে", "বলেন", "বলুন",
    "how", "what", "why", "when", "where", "which", "who", "price", "rate", "can ", "do you", "is it",
    "ki ", "kivabe", "kemon", "koto", "kothay", "keno", "ache", "lagbe", "pabo")


def looks_like_question(text: str) -> bool:
    t = (text or "").lower()
    return any(c in t for c in "?？؟") or any(w in t for w in _QUESTION_WORDS)


async def group_target(message: Message, bot):
    """গ্রুপ/কমেন্টে উত্তর দেওয়ার শর্ত মিললে {text, user_id}, নইলে False।"""
    user = message.from_user
    if not user or user.is_bot or message.is_automatic_forward:
        return False
    sticker = getattr(message, "sticker", None)
    text = (message.text or message.caption or (getattr(sticker, "emoji", "") if sticker else "") or "").strip()
    emoji = bool(sticker) or is_emoji_only(text)
    if emoji and not botset.get_bool("emoji_reply_on"):
        return False
    if text.startswith("/") or (not emoji and (len(text) < 2 or not any(ch.isalnum() for ch in text))):
        return False
    if not reactions.our_group(message.chat, "reply_on"):
        return False
    comment = reactions.is_comment(message)
    if not botset.get_bool("reply_comments_on" if comment else "reply_group_on"):
        return False
    mode = botset.get("reply_mode")
    if mode != "all" and not emoji:  # ইমোজির উত্তরে মোড লাগে না
        me = await bot.me()
        mentioned = bool(me.username and f"@{me.username.lower()}" in text.lower())
        reply_from = getattr(getattr(message.reply_to_message, "from_user", None), "id", None)
        if not (mentioned or reply_from == bot.id or (mode == "question" and looks_like_question(text))):
            return False
    gap = botset.get_int("reply_cooldown")
    key, now = (message.chat.id, user.id), time.monotonic()
    if gap and now - _last_reply.get(key, -1e9) < gap:
        return False
    _last_reply[key] = now
    if len(_last_reply) > 5000:  # স্মৃতি ভরে না যাক
        for old in sorted(_last_reply, key=_last_reply.get)[:2500]:
            _last_reply.pop(old, None)
    return {"text": text, "user_id": user.id, "emoji": emoji}


@router.message(F.chat.type.in_(GROUPS), F.text | F.caption | F.sticker, group_target)
async def group_chat(message: Message, text: str, user_id: int, emoji: bool = False):
    if emoji:  # ইমোজি/স্টিকারে এআই লাগে না, কোটাও খরচ হয় না
        try:
            await message.reply(emoji_back())
        except Exception:
            logging.exception("ইমোজি উত্তর ব্যর্থ")
        return
    if not use_quota(message):  # দৈনিক সীমা শেষ: গ্রুপে চুপ থাকে, বার্তা দিয়ে বিরক্ত করে না
        return
    try:
        answer = await get_ai_reply_async(message.chat.id, text, user_id)  # ইতিহাস প্রতিজনের আলাদা
        if answer and not (answer.startswith(GENERIC_PREFIX) and botset.get("reply_mode") == "all"):
            await message.reply(answer[:4000])
    except Exception:
        logging.exception("গ্রুপ উত্তর ব্যর্থ")


@router.message_reaction()
async def sales_reaction(event: MessageReactionUpdated, bot):
    if event.chat.type != "private" or not event.new_reaction:
        return
    reply = get_reaction_reply(event.chat.id)
    if reply:
        await bot.send_message(event.chat.id, reply)
