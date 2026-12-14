"""Tanishuv Chat Bot — sodda, bitta faylli Aiogram 3 implementatsiyasi.

Ishga tushirish: .env sozlang, pip install -r requirements.txt, python bot.py
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import aiosqlite
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton,
    Message, ReplyKeyboardMarkup,
)
from dotenv import load_dotenv

load_dotenv()
BOT_TOKEN = os.getenv("9009468223:AAEwvmu2OeYXIDTha54uvxlMqgvbd4O9j04", "").strip()
ADMIN_IDS = {int(item.strip()) for item in os.getenv("7740552653", "").split(",") if item.strip().isdigit()}
DATABASE_PATH = os.getenv("DATABASE_PATH", "tanishuv.sqlite3")
FREE_DAILY_LIKES = max(0, int(os.getenv("FREE_DAILY_LIKES", "20")))
ANONYMOUS_CHAT_ENABLED = os.getenv("ANONYMOUS_CHAT_ENABLED", "true").lower() in {"1", "true", "yes"}

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("tanishuv_bot")
router = Router()

MENU = ReplyKeyboardMarkup(keyboard=[
    [KeyboardButton(text="🔎 Tanishuv"), KeyboardButton(text="👤 Mening profilim")],
    [KeyboardButton(text="💞 Matchlarim"), KeyboardButton(text="🎲 Tasodifiy chat")],
    [KeyboardButton(text="⭐ Premium"), KeyboardButton(text="⚙️ Yordam")],
], resize_keyboard=True)

class Registration(StatesGroup):
    name = State()
    birth_date = State()
    gender = State()
    preference = State()
    region = State()
    bio = State()

class AdminBulk(StatesGroup):
    confirmation = State()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_date(value: str) -> date | None:
    try:
        return date.fromisoformat(value.strip())
    except (ValueError, AttributeError):
        return None


def age_years(born: date) -> int:
    today = date.today()
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def is_adult(born: date) -> bool:
    return age_years(born) >= 18


def gender_label(value: str) -> str:
    return {"m": "Erkak", "f": "Ayol", "any": "Barchasi"}.get(value, value)


def profile_keyboard(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="❤️ Like", callback_data=f"like:{user_id}"),
        InlineKeyboardButton(text="➡️ O‘tkazish", callback_data=f"skip:{user_id}"),
    ], [
        InlineKeyboardButton(text="🚫 Bloklash", callback_data=f"block:{user_id}"),
        InlineKeyboardButton(text="⚠️ Shikoyat", callback_data=f"report:{user_id}"),
    ]])


def profile_text(profile: aiosqlite.Row) -> str:
    born = date.fromisoformat(profile["birth_date"])
    district = f", {profile['district']}" if profile["district"] else ""
    bio = profile["bio"] or "Bio kiritilmagan"
    return f"{profile['display_name']}, {age_years(born)}\n📍 {profile['region']}{district}\n\n{bio}"


async def connect() -> aiosqlite.Connection:
    db = await aiosqlite.connect(DATABASE_PATH)
    db.row_factory = aiosqlite.Row
    await db.execute("PRAGMA foreign_keys = ON")
    await db.execute("PRAGMA busy_timeout = 5000")
    return db


async def init_db() -> None:
    Path(DATABASE_PATH).parent.mkdir(parents=True, exist_ok=True)
    db = await connect()
    try:
        await db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_id INTEGER NOT NULL UNIQUE,
            role TEXT NOT NULL DEFAULT 'user',
            status TEXT NOT NULL DEFAULT 'registration',
            created_at TEXT NOT NULL,
            last_active_at TEXT NOT NULL,
            notifications_enabled INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS profiles (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            display_name TEXT NOT NULL,
            birth_date TEXT NOT NULL,
            gender TEXT NOT NULL CHECK(gender IN ('m','f')),
            preference TEXT NOT NULL CHECK(preference IN ('m','f','any')),
            region TEXT NOT NULL,
            district TEXT NOT NULL DEFAULT '',
            bio TEXT NOT NULL DEFAULT '',
            photo_file_id TEXT
        );
        CREATE TABLE IF NOT EXISTS likes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            from_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            to_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            UNIQUE(from_user_id,to_user_id), CHECK(from_user_id != to_user_id)
        );
        CREATE TABLE IF NOT EXISTS matches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_a_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            user_b_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            UNIQUE(user_a_id,user_b_id), CHECK(user_a_id < user_b_id)
        );
        CREATE TABLE IF NOT EXISTS blocks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            blocker_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            blocked_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            UNIQUE(blocker_id,blocked_id), CHECK(blocker_id != blocked_id)
        );
        CREATE TABLE IF NOT EXISTS reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            reporter_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            reported_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            reason TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS subscriptions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            source TEXT NOT NULL,
            starts_at TEXT NOT NULL,
            ends_at TEXT,
            status TEXT NOT NULL DEFAULT 'active',
            note TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            admin_telegram_id INTEGER NOT NULL,
            action TEXT NOT NULL,
            target_telegram_id INTEGER,
            details TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS random_queue (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            queued_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS random_pairs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_a_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            user_b_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            UNIQUE(user_a_id,user_b_id), CHECK(user_a_id < user_b_id)
        );
        CREATE INDEX IF NOT EXISTS idx_users_status ON users(status);
        CREATE INDEX IF NOT EXISTS idx_profile_gender ON profiles(gender,preference);
        CREATE INDEX IF NOT EXISTS idx_likes_from_date ON likes(from_user_id,created_at);
        CREATE INDEX IF NOT EXISTS idx_subscriptions_user_status ON subscriptions(user_id,status);
        """)
        await db.commit()
    finally:
        await db.close()


async def get_user(db: aiosqlite.Connection, telegram_id: int, create: bool = True) -> aiosqlite.Row | None:
    row = await (await db.execute("SELECT * FROM users WHERE telegram_id=?", (telegram_id,))).fetchone()
    if row is None and create:
        stamp = now_iso()
        await db.execute("INSERT INTO users(telegram_id,created_at,last_active_at) VALUES(?,?,?)", (telegram_id, stamp, stamp))
        await db.commit()
        row = await (await db.execute("SELECT * FROM users WHERE telegram_id=?", (telegram_id,))).fetchone()
    elif row is not None:
        await db.execute("UPDATE users SET last_active_at=? WHERE id=?", (now_iso(), row["id"]))
        await db.commit()
        row = await (await db.execute("SELECT * FROM users WHERE id=?", (row["id"],))).fetchone()
    return row


async def get_profile(db: aiosqlite.Connection, user_id: int) -> aiosqlite.Row | None:
    return await (await db.execute("SELECT * FROM profiles WHERE user_id=?", (user_id,))).fetchone()


async def premium_active(db: aiosqlite.Connection, user_id: int) -> bool:
    stamp = now_iso()
    row = await (await db.execute(
        "SELECT id FROM subscriptions WHERE user_id=? AND status='active' AND (ends_at IS NULL OR ends_at>?) ORDER BY ends_at IS NOT NULL, ends_at DESC LIMIT 1",
        (user_id, stamp),
    )).fetchone()
    await db.execute("UPDATE subscriptions SET status='expired' WHERE user_id=? AND status='active' AND ends_at IS NOT NULL AND ends_at<=?", (user_id, stamp))
    await db.commit()
    return row is not None


async def is_blocked(db: aiosqlite.Connection, first: int, second: int) -> bool:
    row = await (await db.execute("SELECT 1 FROM blocks WHERE (blocker_id=? AND blocked_id=?) OR (blocker_id=? AND blocked_id=?) LIMIT 1", (first, second, second, first))).fetchone()
    return row is not None


async def end_random_pair(db: aiosqlite.Connection, user_id: int) -> int | None:
    row = await (await db.execute("SELECT user_a_id,user_b_id FROM random_pairs WHERE active=1 AND (user_a_id=? OR user_b_id=?) LIMIT 1", (user_id, user_id))).fetchone()
    if not row:
        return None
    peer = row["user_b_id"] if row["user_a_id"] == user_id else row["user_a_id"]
    await db.execute("UPDATE random_pairs SET active=0 WHERE active=1 AND ((user_a_id=? AND user_b_id=?) OR (user_a_id=? AND user_b_id=?))", (min(user_id,peer),max(user_id,peer),max(user_id,peer),min(user_id,peer)))
    return peer


async def render_profile(message: Message, profile: aiosqlite.Row, user_id: int) -> None:
    caption = profile_text(profile)
    if profile["photo_file_id"]:
        await message.answer_photo(profile["photo_file_id"], caption=caption, reply_markup=profile_keyboard(user_id))
    else:
        await message.answer(caption, reply_markup=profile_keyboard(user_id))


async def show_next(message: Message) -> None:
    db = await connect()
    try:
        user = await get_user(db, message.from_user.id)
        mine = await get_profile(db, user["id"])
        if not mine or user["status"] != "active":
            await message.answer("Avval /start orqali profilingizni yarating.")
            return
        sql = """
        SELECT p.*,u.id AS target_id FROM profiles p JOIN users u ON u.id=p.user_id
        WHERE u.status='active' AND u.id!=? AND p.gender=?
          AND (p.preference=? OR p.preference='any')
          AND NOT EXISTS (SELECT 1 FROM likes l WHERE l.from_user_id=? AND l.to_user_id=u.id)
          AND NOT EXISTS (SELECT 1 FROM blocks b WHERE (b.blocker_id=? AND b.blocked_id=u.id) OR (b.blocker_id=u.id AND b.blocked_id=?))
        ORDER BY u.last_active_at DESC LIMIT 1
        """
        row = await (await db.execute(sql, (user["id"], mine["preference"], mine["gender"], user["id"], user["id"], user["id"]))).fetchone()
        if not row:
            await message.answer("Hozircha mos yangi profil topilmadi. Keyinroq yana urinib ko‘ring.")
            return
        await render_profile(message, row, row["target_id"])
    finally:
        await db.close()


@router.message(CommandStart())
async def start(message: Message, state: FSMContext) -> None:
    await state.clear()
    db = await connect()
    try:
        user = await get_user(db, message.from_user.id)
        profile = await get_profile(db, user["id"])
        if profile and user["status"] == "active":
            await message.answer("Xush kelibsiz!", reply_markup=MENU)
            return
    finally:
        await db.close()
    keyboard = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ 18+ tasdiqlayman", callback_data="age:yes"),
        InlineKeyboardButton(text="❌ Yo‘q", callback_data="age:no"),
    ]])
    await message.answer(
        "Tanishuv Chat Bot faqat 18 yoshdan kattalar uchun. Davom etish orqali 18+ ekaningizni va xizmat qoidalariga roziligingizni tasdiqlaysiz.\n\n"
        "Bot boshqa foydalanuvchilarga Telegram username yoki telefon raqamingizni uzatmaydi. Xavfsizlik va shikoyatlarni ko‘rib chiqish maqsadida zarur texnik ma’lumotlar saqlanishi mumkin.",
        reply_markup=keyboard,
    )


@router.callback_query(F.data.startswith("age:"))
async def age_confirm(callback: CallbackQuery, state: FSMContext) -> None:
    if callback.data == "age:no":
        await callback.message.answer("Xizmatdan foydalanish uchun 18 yosh yoki undan katta bo‘lish talab qilinadi.")
        await callback.answer()
        return
    await state.set_state(Registration.name)
    await callback.message.answer("Ko‘rinadigan ismingizni yozing (2–60 belgi):")
    await callback.answer()


@router.message(Registration.name)
async def registration_name(message: Message, state: FSMContext) -> None:
    value = (message.text or "").strip()
    if not 2 <= len(value) <= 60:
        await message.answer("Ism 2–60 belgi bo‘lishi kerak.")
        return
    await state.update_data(name=value)
    await state.set_state(Registration.birth_date)
    await message.answer("Tug‘ilgan sanangizni YYYY-MM-DD shaklida yozing (masalan: 1998-05-20).")


@router.message(Registration.birth_date)
async def registration_birth(message: Message, state: FSMContext) -> None:
    born = parse_date(message.text or "")
    if not born or born > date.today():
        await message.answer("Sanani YYYY-MM-DD shaklida to‘g‘ri kiriting.")
        return
    if not is_adult(born):
        await state.clear()
        await message.answer("18 yoshdan kichiklar xizmatdan foydalana olmaydi.")
        return
    await state.update_data(birth_date=born.isoformat())
    await state.set_state(Registration.gender)
    await message.answer("Jinsingizni tanlang:", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Erkak", callback_data="gender:m"),
        InlineKeyboardButton(text="Ayol", callback_data="gender:f"),
    ]]))


@router.callback_query(Registration.gender, F.data.startswith("gender:"))
async def registration_gender(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(gender=callback.data.split(":", 1)[1])
    await state.set_state(Registration.preference)
    await callback.message.answer("Kimlar bilan tanishmoqchisiz?", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Erkaklar", callback_data="pref:m"),
        InlineKeyboardButton(text="Ayollar", callback_data="pref:f"),
    ], [InlineKeyboardButton(text="Barchasi", callback_data="pref:any")]]))
    await callback.answer()


@router.callback_query(Registration.preference, F.data.startswith("pref:"))
async def registration_preference(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(preference=callback.data.split(":", 1)[1])
    await state.set_state(Registration.region)
    await callback.message.answer("Viloyat va tumanni vergul bilan kiriting (masalan: Toshkent shahri, Chilonzor). Aniq manzil yoki GPS yubormang.")
    await callback.answer()


@router.message(Registration.region)
async def registration_region(message: Message, state: FSMContext) -> None:
    parts = [part.strip() for part in (message.text or "").split(",", 1)]
    if not parts[0] or len(parts[0]) > 80 or (len(parts) > 1 and len(parts[1]) > 80):
        await message.answer("Hudud ma’lumotini qaytadan yozing.")
        return
    await state.update_data(region=parts[0], district=parts[1] if len(parts) == 2 else "")
    await state.set_state(Registration.bio)
    await message.answer("O‘zingiz haqingizda qisqa ma’lumot yozing (500 belgigacha). Bio bo‘lmasa '-' yuboring.")


@router.message(Registration.bio)
async def registration_bio(message: Message, state: FSMContext) -> None:
    bio = (message.text or "").strip()
    if len(bio) > 500:
        await message.answer("Bio 500 belgidan oshmasin.")
        return
    data = await state.get_data()
    db = await connect()
    try:
        user = await get_user(db, message.from_user.id)
        await db.execute("""INSERT INTO profiles(user_id,display_name,birth_date,gender,preference,region,district,bio)
        VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET display_name=excluded.display_name,birth_date=excluded.birth_date,
        gender=excluded.gender,preference=excluded.preference,region=excluded.region,district=excluded.district,bio=excluded.bio""",
        (user["id"], data["name"], data["birth_date"], data["gender"], data["preference"], data["region"], data["district"], "" if bio == "-" else bio))
        await db.execute("UPDATE users SET status='active' WHERE id=?", (user["id"],))
        await db.commit()
    finally:
        await db.close()
    await state.clear()
    await message.answer("Profilingiz yaratildi va faollashtirildi. Rasmni profil bo‘limidan yuborishingiz mumkin.", reply_markup=MENU)


@router.message(F.text == "👤 Mening profilim")
async def my_profile(message: Message) -> None:
    db = await connect()
    try:
        user = await get_user(db, message.from_user.id)
        profile = await get_profile(db, user["id"])
        if not profile:
            await message.answer("Avval /start orqali ro‘yxatdan o‘ting.")
            return
        premium = await premium_active(db, user["id"])
        text = profile_text(profile) + f"\n\nHolat: {'Premium' if premium else 'Bepul'}"
        keyboard = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="🙈 Yashirish", callback_data="profile:hide"),
            InlineKeyboardButton(text="👁 Ko‘rsatish", callback_data="profile:show"),
        ], [InlineKeyboardButton(text="🗑 Profilni o‘chirish", callback_data="profile:delete")]])
        if profile["photo_file_id"]:
            await message.answer_photo(profile["photo_file_id"], caption=text, reply_markup=keyboard)
        else:
            await message.answer(text, reply_markup=keyboard)
    finally:
        await db.close()


@router.message(F.photo)
async def save_photo(message: Message) -> None:
    db = await connect()
    try:
        user = await get_user(db, message.from_user.id)
        await db.execute("UPDATE profiles SET photo_file_id=? WHERE user_id=?", (message.photo[-1].file_id, user["id"]))
        await db.commit()
        await message.answer("Profil rasmingiz saqlandi.")
    finally:
        await db.close()


@router.callback_query(F.data.startswith("profile:"))
async def profile_action(callback: CallbackQuery) -> None:
    action = callback.data.split(":", 1)[1]
    db = await connect()
    try:
        user = await get_user(db, callback.from_user.id)
        if action == "delete":
            await db.execute("DELETE FROM users WHERE id=?", (user["id"],))
            await db.commit()
            await callback.message.answer("Profil va unga bog‘liq ma’lumotlar o‘chirildi. Qayta boshlash uchun /start bosing.")
        else:
            status = "hidden" if action == "hide" else "active"
            await db.execute("UPDATE users SET status=? WHERE id=?", (status, user["id"]))
            await db.commit()
            await callback.message.answer("Profil holati yangilandi.")
    finally:
        await db.close()
    await callback.answer()


@router.message(F.text == "🔎 Tanishuv")
async def discovery(message: Message) -> None:
    await show_next(message)


@router.callback_query(F.data.startswith("skip:"))
async def skip_profile(callback: CallbackQuery) -> None:
    await callback.answer("O‘tkazildi.")
    await show_next(callback.message)


@router.callback_query(F.data.startswith("like:"))
async def like_profile(callback: CallbackQuery) -> None:
    target_id = int(callback.data.split(":", 1)[1])
    db = await connect()
    matched_peer_tg = None
    try:
        user = await get_user(db, callback.from_user.id)
        target = await (await db.execute("SELECT * FROM users WHERE id=? AND status='active'", (target_id,))).fetchone()
        if not target or target_id == user["id"] or await is_blocked(db, user["id"], target_id):
            await callback.answer("Bu profil hozir mavjud emas.", show_alert=True)
            return
        premium = await premium_active(db, user["id"])
        if not premium and FREE_DAILY_LIKES:
            since = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
            count = await (await db.execute("SELECT COUNT(*) FROM likes WHERE from_user_id=? AND created_at>=?", (user["id"], since))).fetchone()
            if count[0] >= FREE_DAILY_LIKES:
                await callback.answer("Bugungi bepul Like limitingiz tugadi.", show_alert=True)
                return
        await db.execute("INSERT OR IGNORE INTO likes(from_user_id,to_user_id,created_at) VALUES(?,?,?)", (user["id"], target_id, now_iso()))
        reverse = await (await db.execute("SELECT 1 FROM likes WHERE from_user_id=? AND to_user_id=?", (target_id, user["id"]))).fetchone()
        if reverse:
            a, b = sorted((user["id"], target_id))
            await db.execute("INSERT OR IGNORE INTO matches(user_a_id,user_b_id,created_at) VALUES(?,?,?)", (a, b, now_iso()))
            matched_peer_tg = target["telegram_id"]
        await db.commit()
    finally:
        await db.close()
    if matched_peer_tg:
        await callback.message.answer("💞 Sizlarda o‘zaro Match! Endi ‘Matchlarim’ bo‘limidan suhbatni boshlang.")
        try:
            await callback.bot.send_message(matched_peer_tg, "💞 Sizda yangi Match bor! ‘Matchlarim’ bo‘limidan suhbatni boshlang.")
        except Exception:
            log.info("Match notification failed for telegram id %s", matched_peer_tg)
    else:
        await callback.answer("Like yuborildi.")
    await show_next(callback.message)


@router.message(F.text == "💞 Matchlarim")
@router.message(Command("matches"))
async def show_matches(message: Message) -> None:
    db = await connect()
    try:
        user = await get_user(db, message.from_user.id)
        rows = await (await db.execute("""SELECT m.id,CASE WHEN m.user_a_id=? THEN m.user_b_id ELSE m.user_a_id END AS peer_id,p.display_name
        FROM matches m JOIN profiles p ON p.user_id=CASE WHEN m.user_a_id=? THEN m.user_b_id ELSE m.user_a_id END
        WHERE m.active=1 AND (m.user_a_id=? OR m.user_b_id=?) ORDER BY m.id DESC LIMIT 50""", (user["id"], user["id"], user["id"], user["id"]))).fetchall()
        if not rows:
            await message.answer("Hozircha faol Match yo‘q.")
            return
        buttons = [[InlineKeyboardButton(text=f"💬 {row['display_name']}", callback_data=f"chat:{row['peer_id']}")] for row in rows]
        await message.answer("Suhbatni boshlash uchun Matchni tanlang:", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    finally:
        await db.close()


@router.callback_query(F.data.startswith("chat:"))
async def choose_chat(callback: CallbackQuery, state: FSMContext) -> None:
    peer_id = int(callback.data.split(":", 1)[1])
    db = await connect()
    try:
        user = await get_user(db, callback.from_user.id)
        a, b = sorted((user["id"], peer_id))
        valid = await (await db.execute("SELECT 1 FROM matches WHERE user_a_id=? AND user_b_id=? AND active=1", (a, b))).fetchone()
        if not valid or await is_blocked(db, user["id"], peer_id):
            await callback.answer("Faol Match mavjud emas.", show_alert=True)
            return
    finally:
        await db.close()
    await state.update_data(chat_peer_id=peer_id, chat_mode="match")
    await callback.message.answer("Chat ochildi. Matn yuboring. Tugatish uchun /endchat bosing.")
    await callback.answer()


@router.message(Command("endchat"))
async def end_chat(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    peer_id = data.get("chat_peer_id")
    await state.update_data(chat_peer_id=None, chat_mode=None)
    db = await connect()
    try:
        user = await get_user(db, message.from_user.id)
        await db.execute("DELETE FROM random_queue WHERE user_id=?", (user["id"],))
        if data.get("chat_mode") == "random" and peer_id:
            peer_user_id = await end_random_pair(db, user["id"])
            peer = await (await db.execute("SELECT telegram_id FROM users WHERE id=?", (peer_user_id,))).fetchone() if peer_user_id else None
        else:
            peer = None
        await db.commit()
    finally:
        await db.close()
    if peer:
        try:
            await message.bot.send_message(peer["telegram_id"], "Suhbatdoshingiz anonim chatni yakunladi.")
        except Exception:
            pass
    await message.answer("Suhbat yakunlandi.", reply_markup=MENU)


@router.message(Command("block"))
async def block_command(message: Message) -> None:
    parts = (message.text or "").split()
    if len(parts) != 2 or not parts[1].isdigit():
        await message.answer("Foydalanish: /block TELEGRAM_ID. Matchlarim bo‘limida suhbatdosh tanlab, chatdan ham foydalanishingiz mumkin.")
        return
    db = await connect()
    try:
        user = await get_user(db, message.from_user.id)
        target = await (await db.execute("SELECT id FROM users WHERE telegram_id=?", (int(parts[1]),))).fetchone()
        if not target or target["id"] == user["id"]:
            await message.answer("Foydalanuvchi topilmadi.")
            return
        await db.execute("INSERT OR IGNORE INTO blocks(blocker_id,blocked_id,created_at) VALUES(?,?,?)", (user["id"], target["id"], now_iso()))
        a, b = sorted((user["id"], target["id"]))
        await db.execute("UPDATE matches SET active=0 WHERE user_a_id=? AND user_b_id=?", (a, b))
        await db.commit()
        await message.answer("Foydalanuvchi bloklandi; Match yopildi.")
    finally:
        await db.close()


@router.callback_query(F.data.startswith("block:"))
async def block_callback(callback: CallbackQuery) -> None:
    target_id = int(callback.data.split(":", 1)[1])
    db = await connect()
    try:
        user = await get_user(db, callback.from_user.id)
        if target_id == user["id"]:
            await callback.answer("Bu amal bajarilmadi.", show_alert=True)
            return
        await db.execute("INSERT OR IGNORE INTO blocks(blocker_id,blocked_id,created_at) VALUES(?,?,?)", (user["id"], target_id, now_iso()))
        a, b = sorted((user["id"], target_id))
        await db.execute("UPDATE matches SET active=0 WHERE user_a_id=? AND user_b_id=?", (a, b))
        await db.commit()
    finally:
        await db.close()
    await callback.answer("Foydalanuvchi bloklandi.", show_alert=True)


@router.callback_query(F.data.startswith("report:"))
async def report_callback(callback: CallbackQuery) -> None:
    target_id = int(callback.data.split(":", 1)[1])
    db = await connect()
    try:
        user = await get_user(db, callback.from_user.id)
        exists = await (await db.execute("SELECT 1 FROM users WHERE id=?", (target_id,))).fetchone()
        if exists and target_id != user["id"]:
            await db.execute("INSERT INTO reports(reporter_id,reported_id,reason,created_at) VALUES(?,?,?,?)", (user["id"], target_id, "Foydalanuvchi shikoyati", now_iso()))
            await db.commit()
    finally:
        await db.close()
    await callback.answer("Shikoyatingiz qabul qilindi.", show_alert=True)


@router.message(F.text == "🎲 Tasodifiy chat")
async def random_info(message: Message) -> None:
    if not ANONYMOUS_CHAT_ENABLED:
        await message.answer("Tasodifiy chat vaqtincha o‘chirilgan.")
        return
    keyboard = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Roziman, qidirish", callback_data="random:join"),
        InlineKeyboardButton(text="Bekor", callback_data="random:cancel"),
    ]])
    await message.answer("Tasodifiy chatda suhbatdoshingizga profilingiz, username va telefoningiz uzatilmaydi. Biroq xavfsizlik hamda shikoyatlarni tekshirish uchun bot zarur texnik ma’lumotlarni saqlashi mumkin. Davom etishga rozimisiz?", reply_markup=keyboard)


@router.callback_query(F.data == "random:join")
async def random_join(callback: CallbackQuery, state: FSMContext) -> None:
    if not ANONYMOUS_CHAT_ENABLED:
        await callback.answer("Tasodifiy chat o‘chirilgan.", show_alert=True)
        return
    db = await connect()
    peer_tg = None
    try:
        user = await get_user(db, callback.from_user.id)
        profile = await get_profile(db, user["id"])
        if not profile or user["status"] != "active":
            await callback.answer("Avval faol profil yarating.", show_alert=True)
            return
        active = await (await db.execute("SELECT user_a_id,user_b_id FROM random_pairs WHERE active=1 AND (user_a_id=? OR user_b_id=?)", (user["id"], user["id"]))).fetchone()
        if active:
            await callback.answer("Siz allaqachon anonim chatdasiz.", show_alert=True)
            return
        await db.execute("BEGIN IMMEDIATE")
        waiting = await (await db.execute("SELECT q.user_id,u.telegram_id FROM random_queue q JOIN users u ON u.id=q.user_id WHERE q.user_id!=? ORDER BY q.queued_at LIMIT 1", (user["id"],))).fetchone()
        if waiting:
            peer_id = waiting["user_id"]
            if await is_blocked(db, user["id"], peer_id):
                await db.execute("DELETE FROM random_queue WHERE user_id=?", (peer_id,))
                await db.execute("INSERT OR REPLACE INTO random_queue(user_id,queued_at) VALUES(?,?)", (user["id"], now_iso()))
            else:
                a, b = sorted((user["id"], peer_id))
                await db.execute("DELETE FROM random_queue WHERE user_id IN (?,?)", (user["id"], peer_id))
                await db.execute("INSERT OR IGNORE INTO random_pairs(user_a_id,user_b_id,active,created_at) VALUES(?,?,1,?)", (a, b, now_iso()))
                peer_tg = waiting["telegram_id"]
        else:
            await db.execute("INSERT OR REPLACE INTO random_queue(user_id,queued_at) VALUES(?,?)", (user["id"], now_iso()))
        await db.commit()
        if peer_tg:
            peer_user = await (await db.execute("SELECT id FROM users WHERE telegram_id=?", (peer_tg,))).fetchone()
            await state.update_data(chat_peer_id=peer_user["id"], chat_mode="random")
        else:
            await state.update_data(chat_peer_id=None, chat_mode="random_wait")
    except Exception:
        await db.rollback()
        raise
    finally:
        await db.close()
    if peer_tg:
        await callback.message.answer("Anonim suhbatdosh topildi. Xabarlaringiz anonim uzatiladi. Tugatish: /endchat")
        try:
            await callback.bot.send_message(peer_tg, "Anonim suhbatdosh topildi. Xabarlaringiz anonim uzatiladi. Tugatish: /endchat")
        except Exception:
            pass
    else:
        await callback.message.answer("Siz navbatga qo‘shildingiz. Juft topilganda xabar beramiz. Bekor qilish: /random_cancel")
    await callback.answer()


@router.callback_query(F.data == "random:cancel")
@router.message(Command("random_cancel"))
async def random_cancel(event: CallbackQuery | Message, state: FSMContext | None = None) -> None:
    if isinstance(event, CallbackQuery):
        tg_id = event.from_user.id
        answer = event.answer
        reply = event.message.answer
    else:
        tg_id = event.from_user.id
        answer = None
        reply = event.answer
    db = await connect()
    try:
        user = await get_user(db, tg_id)
        await db.execute("DELETE FROM random_queue WHERE user_id=?", (user["id"],))
        await db.commit()
    finally:
        await db.close()
    if state:
        await state.update_data(chat_peer_id=None, chat_mode=None)
    await reply("Tasodifiy chat navbati bekor qilindi.")
    if answer:
        await answer()


@router.message(F.text == "⭐ Premium")
async def premium_info(message: Message) -> None:
    await message.answer("Premium qo‘shimcha imkoniyatlarni beradi. Hozircha bot ichida to‘lov provayderi ulanmagan; shu sababli xarid qilib bo‘lmaydi. Admin faqat bepul sovg‘a Premium bera oladi.")


async def grant_premium(db: aiosqlite.Connection, user_id: int, days: int, admin_id: int, reason: str, source: str = "admin_gift") -> None:
    starts = datetime.now(timezone.utc)
    ends = (starts + timedelta(days=days)).isoformat() if days > 0 else None
    await db.execute("INSERT INTO subscriptions(user_id,source,starts_at,ends_at,status,note) VALUES(?,?,?,?,?,?)", (user_id, source, starts.isoformat(), ends, "active", reason))
    target = await (await db.execute("SELECT telegram_id FROM users WHERE id=?", (user_id,))).fetchone()
    await db.execute("INSERT INTO audit_logs(admin_telegram_id,action,target_telegram_id,details,created_at) VALUES(?,?,?,?,?)", (admin_id, "grant_premium", target["telegram_id"] if target else None, f"days={days}; source={source}; reason={reason}", now_iso()))


@router.message(Command("premium"))
async def admin_premium(message: Message) -> None:
    if message.from_user.id not in ADMIN_IDS:
        await message.answer("Bu buyruq faqat adminlar uchun.")
        return
    parts = (message.text or "").split(maxsplit=3)
    if len(parts) < 3 or not parts[1].isdigit() or not parts[2].isdigit():
        await message.answer("Foydalanish: /premium TELEGRAM_ID KUN [sabab]. 0 = muddatsiz Premium.")
        return
    tg_id, days = int(parts[1]), int(parts[2])
    if days > 3650:
        await message.answer("Muddat 3650 kundan oshmasin.")
        return
    db = await connect()
    try:
        target = await (await db.execute("SELECT id FROM users WHERE telegram_id=?", (tg_id,))).fetchone()
        if not target:
            await message.answer("Foydalanuvchi topilmadi.")
            return
        await grant_premium(db, target["id"], days, message.from_user.id, parts[3] if len(parts) > 3 else "Admin sovg‘asi")
        await db.commit()
    finally:
        await db.close()
    await message.answer("Premium berildi; amal audit jurnaliga yozildi.")
    try:
        await message.bot.send_message(tg_id, "⭐ Sizga admin tomonidan Premium sovg‘a qilindi.")
    except Exception:
        pass


@router.message(Command("bulk_premium"))
async def bulk_premium(message: Message, state: FSMContext) -> None:
    if message.from_user.id not in ADMIN_IDS:
        await message.answer("Bu buyruq faqat adminlar uchun.")
        return
    parts = (message.text or "").split()
    if len(parts) != 2 or not parts[1].isdigit() or int(parts[1]) > 3650:
        await message.answer("Foydalanish: /bulk_premium KUN (0 = muddatsiz). Faqat faol profillar tanlanadi.")
        return
    db = await connect()
    try:
        count = (await (await db.execute("SELECT COUNT(*) FROM users WHERE status='active'")).fetchone())[0]
    finally:
        await db.close()
    days = int(parts[1])
    await state.set_state(AdminBulk.confirmation)
    await state.update_data(bulk_days=days)
    keyboard = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Tasdiqlash", callback_data="bulk:yes"),
        InlineKeyboardButton(text="❌ Bekor", callback_data="bulk:no"),
    ]])
    await message.answer(f"Tasdiqlaysizmi? Faol profilga ega {count} foydalanuvchiga {days if days else 'muddatsiz'} kunlik sovg‘a Premium beriladi. Tasdiqsiz amal bajarilmaydi.", reply_markup=keyboard)


@router.callback_query(AdminBulk.confirmation, F.data.startswith("bulk:"))
async def bulk_confirmation(callback: CallbackQuery, state: FSMContext) -> None:
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("Ruxsat yo‘q.", show_alert=True)
        return
    if callback.data == "bulk:no":
        await state.clear()
        await callback.message.answer("Ommaviy amal bekor qilindi.")
        await callback.answer()
        return
    days = int((await state.get_data()).get("bulk_days", -1))
    if days < 0:
        await state.clear()
        await callback.answer("Tasdiqlash ma’lumoti topilmadi.", show_alert=True)
        return
    db = await connect()
    count = 0
    try:
        users = await (await db.execute("SELECT id FROM users WHERE status='active' ORDER BY id")).fetchall()
        for row in users:
            await grant_premium(db, row["id"], days, callback.from_user.id, "Ommaviy sovg‘a Premium", source="bulk_gift")
            count += 1
            if count % 100 == 0:
                await db.commit()
        await db.commit()
    except Exception:
        await db.rollback()
        log.exception("Bulk premium failed")
        await callback.message.answer(f"Amal xatolik sabab to‘xtadi; {count} akkauntgacha qayta ishlangan bo‘lishi mumkin. Audit jurnalini tekshiring.")
        await state.clear()
        await callback.answer()
        return
    finally:
        await db.close()
    await state.clear()
    await callback.message.answer(f"Bajarildi: {count} foydalanuvchiga Premium berildi.")
    await callback.answer()


@router.message(F.text == "⚙️ Yordam")
async def help_menu(message: Message) -> None:
    await message.answer("Buyruqlar:\n/start — ro‘yxatdan o‘tish\n/matches — Matchlar\n/endchat — suhbatni yakunlash\n/random_cancel — anonim navbatni bekor qilish\n/block TELEGRAM_ID — foydalanuvchini bloklash\n\nSuhbatda Telegram username va telefon raqami boshqa foydalanuvchiga uzatilmaydi. Xavf yoki qoidabuzarlik bo‘lsa profil ostidagi ‘Shikoyat’ tugmasidan foydalaning.")


@router.message(F.text)
async def relay_message(message: Message, state: FSMContext) -> None:
    if not message.text or message.text.startswith("/"):
        return
    data = await state.get_data()
    db = await connect()
    peer_tg = None
    mode = data.get("chat_mode")
    try:
        user = await get_user(db, message.from_user.id)
        if mode == "random_wait":
            random_row = await (await db.execute("SELECT user_a_id,user_b_id FROM random_pairs WHERE active=1 AND (user_a_id=? OR user_b_id=?) LIMIT 1", (user["id"], user["id"]))).fetchone()
            if random_row:
                peer_id = random_row["user_b_id"] if random_row["user_a_id"] == user["id"] else random_row["user_a_id"]
                mode = "random"
                await state.update_data(chat_peer_id=peer_id, chat_mode="random")
            else:
                await message.answer("Hozir navbatdasiz. Juft topilgach suhbat boshlanadi.")
                return
        peer_id = data.get("chat_peer_id")
        if not peer_id:
            # Existing active anonymous partner is recovered after bot restarts.
            random_row = await (await db.execute("SELECT user_a_id,user_b_id FROM random_pairs WHERE active=1 AND (user_a_id=? OR user_b_id=?) LIMIT 1", (user["id"], user["id"]))).fetchone()
            if random_row:
                peer_id = random_row["user_b_id"] if random_row["user_a_id"] == user["id"] else random_row["user_a_id"]
                mode = "random"
            else:
                await message.answer("Xabar yuborish uchun avval ‘Matchlarim’ yoki ‘Tasodifiy chat’dan suhbat boshlang.")
                return
        peer = await (await db.execute("SELECT telegram_id FROM users WHERE id=? AND status='active'", (peer_id,))).fetchone()
        if not peer or await is_blocked(db, user["id"], peer_id):
            await state.update_data(chat_peer_id=None, chat_mode=None)
            await message.answer("Suhbat yopiq yoki foydalanuvchi bloklangan.")
            return
        if mode == "random":
            a, b = sorted((user["id"], peer_id))
            valid = await (await db.execute("SELECT 1 FROM random_pairs WHERE user_a_id=? AND user_b_id=? AND active=1", (a, b))).fetchone()
        else:
            a, b = sorted((user["id"], peer_id))
            valid = await (await db.execute("SELECT 1 FROM matches WHERE user_a_id=? AND user_b_id=? AND active=1", (a, b))).fetchone()
        if not valid:
            await state.update_data(chat_peer_id=None, chat_mode=None)
            await message.answer("Faol suhbat topilmadi. Yangi suhbat tanlang.")
            return
        peer_tg = peer["telegram_id"]
    finally:
        await db.close()
    try:
        await message.bot.send_message(peer_tg, message.text)
        await message.answer("Xabar yuborildi.")
    except Exception:
        await message.answer("Xabar yetkazilmadi. Suhbatdoshingiz botni bloklagan yoki botni ishga tushirmagan bo‘lishi mumkin.")


async def main() -> None:
    if not BOT_TOKEN or BOT_TOKEN == "replace_me":
        raise RuntimeError("BOT_TOKEN topilmadi. .env faylga BotFather tokenini kiriting.")
    await init_db()
    bot = Bot(BOT_TOKEN)
    dispatcher = Dispatcher()
    dispatcher.include_router(router)
    log.info("Bot ishga tushdi; database=%s", DATABASE_PATH)
    try:
        await dispatcher.start_polling(bot, allowed_updates=dispatcher.resolve_used_update_types())
    finally:
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        log.info("Bot to‘xtatildi")
