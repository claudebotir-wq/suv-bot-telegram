# -*- coding: utf-8 -*-
"""
Бот заказа воды 19 л (UZ / RU).
Клиент: язык -> телефон -> локация (один раз) -> заказ в 2 нажатия.
Водитель/владелец: заказ приходит в группу с картой и кнопками статуса.
"""
import asyncio
import json
import re
import time
import logging
import os
import sqlite3
from datetime import datetime, timedelta

import aiohttp
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (BotCommand, BotCommandScopeAllPrivateChats, BotCommandScopeChat, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup,
                           FSInputFile, KeyboardButton, Message, ReplyKeyboardMarkup, ReplyKeyboardRemove)
from dotenv import load_dotenv

BASE = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE, "bot.env"))

TOKEN = os.getenv("TELEGRAM_TOKEN", "").strip()
ADMIN_CHAT_ID = os.getenv("ADMIN_CHAT_ID", "").strip()
FIRM = os.getenv("FIRM_NAME", "Suv yetkazib berish").strip()
PHONE = os.getenv("FIRM_PHONE", "").strip()
CARD_ENV = os.getenv("CARD_NUMBER", "").strip()
CARD_OWNER_ENV = os.getenv("CARD_OWNER", "").strip()
# Кто может менять карту (/karta): ADMIN_CHAT_ID + id из ADMIN_IDS через запятую
ADMIN_IDS = {x.strip() for x in (os.getenv("ADMIN_IDS", "") + "," + ADMIN_CHAT_ID).split(",") if x.strip()}


def _int_env(name, default):
    try:
        return int(os.getenv(name, str(default)).replace(" ", ""))
    except ValueError:
        return default


PRICE = {"water": _int_env("PRICE_WATER", 15000)}
GEMINI_KEY = os.getenv("GEMINI_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-latest").strip()
GEMINI_FALLBACK = ["gemini-flash-latest", "gemini-flash-lite-latest"]
BONUS_MECH_QTY = 5    # 5 ta suv -> mexanik pompa bepul (yangi mijoz)
BONUS_ELEC_QTY = 10   # 10 ta suv oldindan to'lov (karta) -> elektr pompa


def money(n):
    return f"{n:,}".replace(",", " ")

DB = os.path.join(BASE, "orders.db")
BANNER = os.path.join(BASE, "banner.jpg")   # приветствие
BOTTLE = os.path.join(BASE, "bottle.jpg")   # фото бутыли при заказе


async def send_pic(m, path, caption=None):
    """Фото, если файл есть; если нет — бот просто работает без него."""
    if os.path.exists(path):
        try:
            await m.answer_photo(FSInputFile(path), caption=caption)
            return True
        except Exception as e:
            logging.warning("Фото %s не отправилось: %s", path, e)
    return False
router = Router()

# ---------------- ТЕКСТЫ ----------------
T = {
    "uz": {
        "hello": "Assalom Aleykum! {firm} botiga xush kelibsiz.\nTelefon raqamingizni yuboring 👇",
        "send_phone": "📱 Raqamni yuborish",
        "send_loc_ask": "Endi manzilingizni yuboring (bir marta). Haydovchi xaritada ko'radi 👇",
        "send_loc": "📍 Manzilni yuborish",
        "ready": "✅ Tayyor! Endi buyurtma 2 ta tugmada.",
        "m_water": "💧 Suv 19 L", "m_gas": "🔥 Gaz ballon", "m_my": "📦 Buyurtmalarim",
        "m_addr": "📍 Manzilni o'zgartirish", "m_call": "☎️ Aloqa", "m_lang": "🌐 Til",
        "qty": "{name} — nechta? (1 dona {price} so'm)",
        "pay": "To'lov usuli?", "cash": "💵 Naqd", "card": "💳 Karta",
        "confirm": "Buyurtma:\n{name} × {qty} = {sum} so'm\nTo'lov: {pay}\n\nTasdiqlaysizmi?",
        "yes": "✅ Tasdiqlash", "no": "❌ Bekor",
        "sent": "✅ Buyurtma №{id} qabul qilindi! Haydovchi tez orada keladi.",
        "card_info": "💳 Karta: {card}\n👤 {owner}\nTo'lovdan keyin chekni shu yerga yuboring.",
        "bonus_info": "🎁 Yangi mijozlar uchun bonus:\n• 5 ta suvga — mexanik pompa bepul\n• 10 ta suvga oldindan to'lov (karta) — elektr pompa sovg'a",
        "bonus_mech": "🎁 Bonus: mexanik pompa bepul!",
        "bonus_elec": "🎁 Bonus: elektr pompa sovg'a!",
        "m_bonus": "🎁 Bonuslar",
        "m_repeat": "🔁 Avvalgidek",
        "no_last": "Hali buyurtma yo'q. 💧 Suv 19 L tugmasini bosing.",
        "rate_ask": "Yetkazib berishni baholang:",
        "rate_ok": "Rahmat! Bahoingiz: {stars}",
        "remind": "💧 Suvingiz tugab qolmadimi? Odatdagidek buyurtma qilasizmi?\n{name} × {qty}",
        "remind_btn": "🔁 Buyurtma berish",
        "tara": "🫙 Sizda bizning idishlar: {n} ta",
        "cancel": "Bekor qilindi.",
        "none": "Hali buyurtma yo'q.",
        "call": "☎️ {phone}\n🚚 Toshkent bo'ylab yetkazib berish bepul!",
        "need_start": "Iltimos, /start bosing.",
        "st_accepted": "🚚 Buyurtma №{id} qabul qilindi, haydovchi yo'lda.",
        "st_done": "✅ Buyurtma №{id} yetkazildi. Rahmat!",
        "st_cancel": "❌ Buyurtma №{id} bekor qilindi.",
        "check_ok": "✅ Chek yuborildi, rahmat!",
        "water": "Suv 19 L", "gas": "Gaz ballon",
        "status": {"new": "🆕 yangi", "accepted": "🚚 yo'lda", "done": "✅ yetkazildi", "cancel": "❌ bekor"},
    },
    "ru": {
        "hello": "Ассалом Алейкум! Добро пожаловать в бот {firm}.\nОтправьте свой номер телефона 👇",
        "send_phone": "📱 Отправить номер",
        "send_loc_ask": "Теперь отправьте свой адрес (один раз). Водитель увидит его на карте 👇",
        "send_loc": "📍 Отправить адрес",
        "ready": "✅ Готово! Теперь заказ — в 2 нажатия.",
        "m_water": "💧 Вода 19 л", "m_gas": "🔥 Газ баллон", "m_my": "📦 Мои заказы",
        "m_addr": "📍 Изменить адрес", "m_call": "☎️ Связь", "m_lang": "🌐 Язык",
        "qty": "{name} — сколько штук? (1 шт = {price} сум)",
        "pay": "Способ оплаты?", "cash": "💵 Наличные", "card": "💳 Карта",
        "confirm": "Заказ:\n{name} × {qty} = {sum} сум\nОплата: {pay}\n\nПодтверждаете?",
        "yes": "✅ Подтвердить", "no": "❌ Отмена",
        "sent": "✅ Заказ №{id} принят! Водитель скоро приедет.",
        "card_info": "💳 Карта: {card}\n👤 {owner}\nПосле оплаты отправьте чек сюда.",
        "bonus_info": "🎁 Бонус для новых клиентов:\n• 5 бутылей — механическая помпа бесплатно\n• предоплата за 10 бутылей (карта) — электрическая помпа в подарок",
        "bonus_mech": "🎁 Бонус: механическая помпа бесплатно!",
        "bonus_elec": "🎁 Бонус: электрическая помпа в подарок!",
        "m_bonus": "🎁 Бонусы",
        "m_repeat": "🔁 Как в прошлый раз",
        "no_last": "Заказов ещё не было. Нажмите 💧 Вода 19 л.",
        "rate_ask": "Оцените доставку:",
        "rate_ok": "Спасибо! Ваша оценка: {stars}",
        "remind": "💧 Вода не заканчивается? Заказать как обычно?\n{name} × {qty}",
        "remind_btn": "🔁 Заказать",
        "tara": "🫙 У вас наших бутылей: {n} шт",
        "cancel": "Отменено.",
        "none": "Заказов пока нет.",
        "call": "☎️ {phone}\n🚚 Бесплатная доставка по Ташкенту!",
        "need_start": "Пожалуйста, нажмите /start.",
        "st_accepted": "🚚 Заказ №{id} принят, водитель в пути.",
        "st_done": "✅ Заказ №{id} доставлен. Спасибо!",
        "st_cancel": "❌ Заказ №{id} отменён.",
        "check_ok": "✅ Чек отправлен, спасибо!",
        "water": "Вода 19 л", "gas": "Газ баллон",
        "status": {"new": "🆕 новый", "accepted": "🚚 в пути", "done": "✅ доставлен", "cancel": "❌ отменён"},
    },
}


class Reg(StatesGroup):
    phone = State()
    location = State()


# ---------------- БАЗА ----------------
def db():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS clients(
            user_id INTEGER PRIMARY KEY, name TEXT, phone TEXT, lat REAL, lon REAL, lang TEXT)""")
        c.execute("""CREATE TABLE IF NOT EXISTS orders(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, item TEXT, qty INTEGER,
            total INTEGER, pay TEXT, status TEXT, created TEXT)""")
        c.execute("CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT)")
        cols = [r[1] for r in c.execute("PRAGMA table_info(orders)")]
        for col, typ in (("bonus", "TEXT"), ("agent_id", "INTEGER"), ("agent_name", "TEXT"),
                         ("empties", "INTEGER"), ("rating", "INTEGER"), ("created_ts", "TEXT"),
                         ("done_ts", "TEXT")):
            if col not in cols:
                c.execute(f"ALTER TABLE orders ADD COLUMN {col} {typ}")
        ccols = [r[1] for r in c.execute("PRAGMA table_info(clients)")]
        for col, typ in (("tara", "INTEGER DEFAULT 0"), ("remind_ts", "TEXT")):
            if col not in ccols:
                c.execute(f"ALTER TABLE clients ADD COLUMN {col} {typ}")


def is_staff(m_or_cb):
    """Группа агентов или владелец."""
    chat = m_or_cb.message.chat if isinstance(m_or_cb, CallbackQuery) else m_or_cb.chat
    return str(chat.id) == ADMIN_CHAT_ID or str(m_or_cb.from_user.id) in ADMIN_IDS


def map_url(lat, lon):
    return f"https://maps.google.com/?q={lat},{lon}"


def last_order(uid):
    with db() as c:
        return c.execute("SELECT * FROM orders WHERE user_id=? AND status!='cancel' ORDER BY id DESC LIMIT 1",
                         (uid,)).fetchone()


def get_setting(key, default=""):
    with db() as c:
        r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r and r["value"] else default


def set_setting(key, value):
    with db() as c:
        c.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def card_now():
    """Карта из бота (/karta) имеет приоритет над bot.env."""
    return get_setting("card", CARD_ENV), get_setting("card_owner", CARD_OWNER_ENV)


def is_new_client(uid):
    with db() as c:
        n = c.execute("SELECT COUNT(*) FROM orders WHERE user_id=? AND status!='cancel'", (uid,)).fetchone()[0]
    return n == 0


def bonus_for(uid, item, qty, pay):
    if item != "water" or not is_new_client(uid):
        return None
    if qty >= BONUS_ELEC_QTY and pay == "card":
        return "elec"
    if qty >= BONUS_MECH_QTY:
        return "mech"
    return None


def get_client(uid):
    with db() as c:
        return c.execute("SELECT * FROM clients WHERE user_id=?", (uid,)).fetchone()


def lang_of(uid):
    cl = get_client(uid)
    return cl["lang"] if cl and cl["lang"] else "uz"


def menu(lang):
    t = T[lang]
    return ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[
        [KeyboardButton(text=t["m_water"]), KeyboardButton(text=t["m_repeat"])],
        [KeyboardButton(text=t["m_bonus"])],
        [KeyboardButton(text=t["m_my"]), KeyboardButton(text=t["m_addr"])],
        [KeyboardButton(text=t["m_call"]), KeyboardButton(text=t["m_lang"])],
    ])


def ik(rows):
    def b(x):
        if len(x) == 3:
            return InlineKeyboardButton(text=x[0], url=x[1])
        return InlineKeyboardButton(text=x[0], callback_data=x[1])
    return InlineKeyboardMarkup(inline_keyboard=[[b(x) for x in r] for r in rows])


def btn_texts(key):
    return {T["uz"][key], T["ru"][key]}


# ---------------- РЕГИСТРАЦИЯ ----------------
@router.message(CommandStart())
async def start(m: Message, state: FSMContext):
    await state.clear()
    if m.chat.type != "private":
        # В группе агентов меню клиента не нужно — убираем клавиатуру
        await m.answer("ℹ️ Bu guruhda faqat buyurtmalar. Buyurtma berish — bot bilan shaxsiy chatda.\n"
                       "В группе только заказы. Заказать — в личке с ботом.\n/zakazy  /otchet",
                       reply_markup=ReplyKeyboardRemove())
        return
    cl = get_client(m.from_user.id)
    if cl and cl["phone"] and cl["lat"]:
        await m.answer(T[cl["lang"]]["ready"], reply_markup=menu(cl["lang"]))
        return
    await send_pic(m, BANNER, f"💧 {FIRM}")
    await m.answer("Tilni tanlang / Выберите язык:",
                   reply_markup=ik([[("🇺🇿 O'zbekcha", "lang:uz"), ("🇷🇺 Русский", "lang:ru")]]))


@router.callback_query(F.message.chat.type == "private", F.data.startswith("lang:"))
async def set_lang(cb: CallbackQuery, state: FSMContext):
    lang = cb.data.split(":")[1]
    if lang not in T:
        await cb.answer()
        return
    uid = cb.from_user.id
    with db() as c:
        c.execute("INSERT INTO clients(user_id,name,lang) VALUES(?,?,?) "
                  "ON CONFLICT(user_id) DO UPDATE SET lang=excluded.lang",
                  (uid, cb.from_user.full_name, lang))
    await cb.answer()
    cl = get_client(uid)
    if cl["phone"] and cl["lat"]:
        await cb.message.answer(T[lang]["ready"], reply_markup=menu(lang))
        return
    kb = ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True,
                             keyboard=[[KeyboardButton(text=T[lang]["send_phone"], request_contact=True)]])
    await cb.message.answer(T[lang]["hello"].format(firm=FIRM), reply_markup=kb)
    await state.set_state(Reg.phone)


@router.message(F.chat.type == "private", Reg.phone, F.contact)
async def got_phone(m: Message, state: FSMContext):
    lang = lang_of(m.from_user.id)
    with db() as c:
        c.execute("UPDATE clients SET phone=? WHERE user_id=?", (m.contact.phone_number, m.from_user.id))
    await ask_location(m, state, lang)


async def ask_location(m: Message, state: FSMContext, lang):
    kb = ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True,
                             keyboard=[[KeyboardButton(text=T[lang]["send_loc"], request_location=True)]])
    await m.answer(T[lang]["send_loc_ask"], reply_markup=kb)
    await state.set_state(Reg.location)


@router.message(F.chat.type == "private", Reg.location, F.location)
async def got_location(m: Message, state: FSMContext):
    lang = lang_of(m.from_user.id)
    with db() as c:
        c.execute("UPDATE clients SET lat=?, lon=? WHERE user_id=?",
                  (m.location.latitude, m.location.longitude, m.from_user.id))
    await state.clear()
    await m.answer(T[lang]["ready"], reply_markup=menu(lang))
    if is_new_client(m.from_user.id):
        await m.answer(T[lang]["bonus_info"])


def parse_cb(data, n):
    """Разбор callback: защита от кривых/подделанных данных."""
    parts = data.split(":")
    if len(parts) != n:
        return None
    if len(parts) > 1 and parts[1] not in PRICE:
        return None
    if len(parts) > 2 and not (parts[2].isdigit() and 1 <= int(parts[2]) <= 50):
        return None
    if len(parts) > 3 and parts[3] not in ("cash", "card"):
        return None
    return parts


# ---------------- МЕНЮ ----------------
@router.message(F.chat.type == "private", F.text.in_(btn_texts("m_water")))
async def order_start(m: Message):
    cl = get_client(m.from_user.id)
    if not cl or not cl["lat"]:
        await m.answer(T["uz"]["need_start"] + "\n" + T["ru"]["need_start"])
        return
    lang = cl["lang"]
    item = "water"
    rows = [[(str(i), f"q:{item}:{i}") for i in range(1, 6)],
            [(str(i), f"q:{item}:{i}") for i in (6, 8, 10)]]
    text = T[lang]["qty"].format(name=T[lang][item], price=money(PRICE[item]))
    if item == "water" and is_new_client(m.from_user.id):
        text += "\n\n" + T[lang]["bonus_info"]
    await send_pic(m, BOTTLE)
    await m.answer(text, reply_markup=ik(rows))


@router.callback_query(F.message.chat.type == "private", F.data.startswith("q:"))
async def order_qty(cb: CallbackQuery):
    p = parse_cb(cb.data, 3)
    await cb.answer()
    if not p:
        return
    _, item, qty = p
    lang = lang_of(cb.from_user.id)
    await cb.message.edit_text(T[lang]["pay"], reply_markup=ik([[
        (T[lang]["cash"], f"p:{item}:{qty}:cash"), (T[lang]["card"], f"p:{item}:{qty}:card")]]))


@router.callback_query(F.message.chat.type == "private", F.data.startswith("p:"))
async def order_pay(cb: CallbackQuery):
    p = parse_cb(cb.data, 4)
    await cb.answer()
    if not p:
        return
    _, item, qty, pay = p
    text, kb = confirm_view(cb.from_user.id, item, qty, pay)
    await cb.message.edit_text(text, reply_markup=kb)


def confirm_view(uid, item, qty, pay):
    lang = lang_of(uid)
    total = PRICE[item] * int(qty)
    text = T[lang]["confirm"].format(name=T[lang][item], qty=qty, sum=money(total), pay=T[lang][pay])
    b = bonus_for(uid, item, int(qty), pay)
    if b:
        text = text.replace("\n\n", "\n" + T[lang]["bonus_" + b] + "\n\n", 1)
    return text, ik([[(T[lang]["yes"], f"ok:{item}:{qty}:{pay}"), (T[lang]["no"], "no")]])


# Повторный заказ: кнопка в меню и кнопка в напоминании
async def repeat_order(m: Message, uid):
    lang = lang_of(uid)
    cl = get_client(uid)
    o = last_order(uid)
    if not cl or not cl["lat"]:
        await m.answer(T["uz"]["need_start"] + "\n" + T["ru"]["need_start"])
        return
    if not o or o["item"] not in PRICE:
        await m.answer(T[lang]["no_last"])
        return
    text, kb = confirm_view(uid, o["item"], o["qty"], o["pay"])
    await m.answer(text, reply_markup=kb)


@router.message(F.chat.type == "private", F.text.in_(btn_texts("m_repeat")))
async def repeat_btn(m: Message):
    await repeat_order(m, m.from_user.id)


@router.callback_query(F.message.chat.type == "private", F.data == "repeat")
async def repeat_cb(cb: CallbackQuery):
    await cb.answer()
    await repeat_order(cb.message, cb.from_user.id)


@router.callback_query(F.message.chat.type == "private", F.data == "no")
async def order_no(cb: CallbackQuery):
    await cb.answer()
    await cb.message.edit_text(T[lang_of(cb.from_user.id)]["cancel"])


@router.callback_query(F.message.chat.type == "private", F.data.startswith("ok:"))
async def order_ok(cb: CallbackQuery, bot: Bot):
    p = parse_cb(cb.data, 4)
    await cb.answer()
    uid = cb.from_user.id
    cl = get_client(uid)
    if not p or not cl or not cl["lat"]:
        await cb.message.answer(T["uz"]["need_start"] + "\n" + T["ru"]["need_start"])
        return
    _, item, qty, pay = p
    lang = cl["lang"] or "uz"
    total = PRICE[item] * int(qty)
    bonus = bonus_for(uid, item, int(qty), pay)
    with db() as c:
        cur = c.execute("INSERT INTO orders(user_id,item,qty,total,pay,status,created,bonus,created_ts) "
                        "VALUES(?,?,?,?,?,?,?,?,?)",
                        (uid, item, int(qty), total, pay, "new", datetime.now().strftime("%d.%m %H:%M"), bonus,
                         datetime.now().isoformat(timespec="minutes")))
        oid = cur.lastrowid
    sent = T[lang]["sent"].format(id=oid)
    if bonus:
        sent += "\n" + T[lang]["bonus_" + bonus]
    await cb.message.edit_text(sent)
    card, owner = card_now()
    if pay == "card" and card:
        await cb.message.answer(T[lang]["card_info"].format(card=card, owner=owner or "-"))

    # Заказ водителю / в группу
    if ADMIN_CHAT_ID:
        txt = (f"🆕 ЗАКАЗ №{oid}\n{T['ru'][item]} × {qty} = {money(total)} сум\n"
               f"Оплата: {T['ru'][pay]}\n👤 {cl['name']}\n📱 {cl['phone']}\n🕒 {datetime.now():%d.%m %H:%M}")
        if bonus:
            txt += "\n🎁 НОВЫЙ КЛИЕНТ — положена " + (
                "ЭЛЕКТРИЧЕСКАЯ помпа (предоплата 10+)" if bonus == "elec" else "МЕХАНИЧЕСКАЯ помпа (5+ бутылей)")
        txt += f"\n🫙 Тара у клиента: {cl['tara'] or 0} шт"
        note = PENDING_NOTE.pop(uid, None)
        if note:
            txt += f"\n📝 Клиент написал: {note}"
        try:
            await bot.send_message(ADMIN_CHAT_ID, txt, reply_markup=status_kb(oid, cl["lat"], cl["lon"]))
            await bot.send_location(ADMIN_CHAT_ID, cl["lat"], cl["lon"])
        except Exception as e:
            logging.error("Не смог отправить заказ в группу (проверь ADMIN_CHAT_ID): %s", e)


def status_kb(oid, lat, lon):
    return ik([[("🚚 Принял", f"st:accepted:{oid}"), ("✅ Доставлено", f"st:done:{oid}")],
               [("📍 Карта", map_url(lat, lon), "url"), ("❌ Отмена", f"st:cancel:{oid}")]])


@router.callback_query(F.data.startswith("st:"))
async def order_status(cb: CallbackQuery, bot: Bot):
    parts = cb.data.split(":")
    if len(parts) != 3 or parts[1] not in ("accepted", "done", "cancel") or not is_staff(cb):
        await cb.answer()
        return
    _, st, oid = parts
    with db() as c:
        o = c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    if not o:
        await cb.answer("Нет такого заказа")
        return
    if o["status"] in ("done", "cancel"):
        await cb.answer("Заказ уже закрыт", show_alert=True)
        return
    who = cb.from_user.full_name
    if st == "accepted":
        if o["status"] == "accepted" and o["agent_id"] and o["agent_id"] != cb.from_user.id:
            await cb.answer(f"Уже взял: {o['agent_name']}", show_alert=True)
            return
        with db() as c:
            c.execute("UPDATE orders SET status='accepted', agent_id=?, agent_name=? WHERE id=?",
                      (cb.from_user.id, who, oid))
        await cb.answer("OK")
        await cb.message.edit_text(cb.message.text + f"\n\n🚚 ПРИНЯЛ — {who}", reply_markup=cb.message.reply_markup)
        await notify_client(bot, o, "st_accepted")
        return
    if st == "cancel":
        with db() as c:
            c.execute("UPDATE orders SET status='cancel' WHERE id=?", (oid,))
        await cb.answer("OK")
        await cb.message.edit_text(cb.message.text + f"\n\n❌ ОТМЕНЁН — {who}", reply_markup=None)
        await notify_client(bot, o, "st_cancel")
        return
    # Доставлено -> сначала спросить, сколько пустых бутылей забрали
    await cb.answer()
    n = min(int(o["qty"]), 10)
    nums = [(str(i), f"e:{oid}:{i}") for i in range(0, n + 1)]
    rows = [nums[i:i + 6] for i in range(0, len(nums), 6)]
    rows.append([("↩️ Назад", f"eb:{oid}")])
    await cb.message.edit_reply_markup(reply_markup=ik(rows))
    await cb.message.reply(f"🫙 Заказ №{oid}: сколько ПУСТЫХ бутылей забрали? (кнопки под заказом)")


@router.callback_query(F.data.startswith("eb:"))
async def empties_back(cb: CallbackQuery):
    if not is_staff(cb):
        await cb.answer()
        return
    oid = cb.data.split(":")[1]
    with db() as c:
        o = c.execute("SELECT o.*, c.lat, c.lon FROM orders o JOIN clients c ON c.user_id=o.user_id WHERE o.id=?",
                      (oid,)).fetchone()
    await cb.answer()
    if o:
        await cb.message.edit_reply_markup(reply_markup=status_kb(oid, o["lat"], o["lon"]))


@router.callback_query(F.data.startswith("e:"))
async def empties_done(cb: CallbackQuery, bot: Bot):
    parts = cb.data.split(":")
    if len(parts) != 3 or not parts[2].isdigit() or not is_staff(cb):
        await cb.answer()
        return
    oid, empties = parts[1], int(parts[2])
    with db() as c:
        o = c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        if not o or o["status"] in ("done", "cancel"):
            await cb.answer("Заказ уже закрыт", show_alert=True)
            return
        agent_id = cb.from_user.id            # в отчёт идёт тот, кто доставил
        agent_name = cb.from_user.full_name
        c.execute("UPDATE orders SET status='done', empties=?, agent_id=?, agent_name=?, done_ts=? WHERE id=?",
                  (empties, agent_id, agent_name, datetime.now().isoformat(timespec="minutes"), oid))
        if o["item"] == "water":
            c.execute("UPDATE clients SET tara=MAX(0, COALESCE(tara,0)+?-?) WHERE user_id=?",
                      (o["qty"], empties, o["user_id"]))
        tara = c.execute("SELECT tara FROM clients WHERE user_id=?", (o["user_id"],)).fetchone()["tara"]
    await cb.answer("OK")
    await cb.message.edit_text(
        cb.message.text + f"\n\n✅ ДОСТАВЛЕНО — {cb.from_user.full_name}\n🫙 Пустых забрали: {empties}, "
                          f"тара у клиента теперь: {tara} шт", reply_markup=None)
    lang = lang_of(o["user_id"])
    await notify_client(bot, o, "st_done", extra="\n" + T[lang]["tara"].format(n=tara))
    try:
        await bot.send_message(o["user_id"], T[lang]["rate_ask"],
                               reply_markup=ik([[("⭐" * i, f"rt:{oid}:{i}") for i in range(1, 4)],
                                                [("⭐" * i, f"rt:{oid}:{i}") for i in range(4, 6)]]))
    except Exception:
        pass


async def notify_client(bot, o, key, extra=""):
    lang = lang_of(o["user_id"])
    try:
        await bot.send_message(o["user_id"], T[lang][key].format(id=o["id"]) + extra)
    except Exception:
        pass


# Оценка доставки клиентом
@router.callback_query(F.data.startswith("rt:"))
async def rate(cb: CallbackQuery, bot: Bot):
    parts = cb.data.split(":")
    if len(parts) != 3 or not parts[2].isdigit() or not 1 <= int(parts[2]) <= 5:
        await cb.answer()
        return
    oid, n = parts[1], int(parts[2])
    with db() as c:
        o = c.execute("SELECT * FROM orders WHERE id=? AND user_id=?", (oid, cb.from_user.id)).fetchone()
        if not o or o["rating"]:
            await cb.answer()
            return
        c.execute("UPDATE orders SET rating=? WHERE id=?", (n, oid))
    await cb.answer("OK")
    lang = lang_of(cb.from_user.id)
    await cb.message.edit_text(T[lang]["rate_ok"].format(stars="⭐" * n))
    if n <= 3:
        cl = get_client(cb.from_user.id)
        txt = (f"⚠️ ПЛОХАЯ ОЦЕНКА {'⭐' * n} ({n}/5)\nЗаказ №{oid}, агент: {o['agent_name'] or '-'}\n"
               f"👤 {cl['name']}  📱 {cl['phone']}")
        for owner in ADMIN_IDS:
            if owner.startswith("-"):
                continue   # только владельцу в личку, не в группу агентов
            try:
                await bot.send_message(owner, txt)
            except Exception:
                pass


# Список незакрытых заказов для агентов: /zakazy
@router.message(Command("zakazy"))
async def open_orders(m: Message):
    if not is_staff(m):
        return
    with db() as c:
        rows = c.execute("SELECT o.*, c.name, c.phone, c.lat, c.lon, c.tara FROM orders o "
                         "JOIN clients c ON c.user_id=o.user_id WHERE o.status IN ('new','accepted') "
                         "ORDER BY o.id").fetchall()
    if not rows:
        await m.answer("✅ Незакрытых заказов нет.")
        return
    new = [r for r in rows if r["status"] == "new"]
    acc = [r for r in rows if r["status"] == "accepted"]

    def line(r):
        s_ = f"№{r['id']} {r['created']} — {r['qty']} шт, {T['ru'][r['pay']]}, 📱 {r['phone']}"
        if r["status"] == "accepted":
            s_ += f"\n    🚚 везёт: {r['agent_name'] or '-'}"
        return s_

    for title, part in (("🆕 НОВЫЕ (никто не взял)", new), ("🚚 В ПУТИ", acc)):
        if not part:
            continue
        for i in range(0, len(part), 30):   # не больше 30 заказов в одном сообщении
            chunk = part[i:i + 30]
            text = f"{title}: {len(part)}\n\n" + "\n".join(line(r) for r in chunk)
            btns = [(f"📍 №{r['id']}", map_url(r["lat"], r["lon"]), "url") for r in chunk]
            await m.answer(text, reply_markup=ik([btns[j:j + 3] for j in range(0, len(btns), 3)]))


@router.message(F.chat.type == "private", F.text.in_(btn_texts("m_my")))
async def my_orders(m: Message):
    lang = lang_of(m.from_user.id)
    with db() as c:
        rows = c.execute("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 5", (m.from_user.id,)).fetchall()
    if not rows:
        await m.answer(T[lang]["none"])
        return
    lines = [f"№{r['id']} {r['created']} — {T[lang][r['item']]} × {r['qty']} — {T[lang]['status'][r['status']]}"
             for r in rows]
    await m.answer("\n".join(lines))


@router.message(F.chat.type == "private", F.text.in_(btn_texts("m_addr")))
async def change_addr(m: Message, state: FSMContext):
    await ask_location(m, state, lang_of(m.from_user.id))


@router.message(F.chat.type == "private", F.text.in_(btn_texts("m_call")))
async def call(m: Message):
    await m.answer(T[lang_of(m.from_user.id)]["call"].format(phone=(PHONE or "-").replace(",", "\n☎️ ")))


# Старая кнопка газа у клиентов: газа больше нет — просто обновляем меню
@router.message(F.chat.type == "private", F.text.in_(btn_texts("m_gas")))
async def gas_removed(m: Message):
    lang = lang_of(m.from_user.id)
    await m.answer(T[lang]["ready"], reply_markup=menu(lang))


@router.message(F.chat.type == "private", F.text.in_(btn_texts("m_bonus")))
async def bonus_menu(m: Message):
    await m.answer(T[lang_of(m.from_user.id)]["bonus_info"])


# Смена карты владельцем: /karta 8600 1234 5678 9012 Ism Familiya
# В группе кто-то нажал старую кнопку меню клиента -> просто убираем клавиатуру
MENU_KEYS = ("m_water", "m_repeat", "m_my", "m_addr", "m_call", "m_gas", "m_bonus", "m_lang")


@router.message(F.chat.type != "private", F.text.func(lambda t: any(t in btn_texts(k) for k in MENU_KEYS)))
async def group_menu_press(m: Message):
    await m.answer("ℹ️ Buyurtma — bot bilan shaxsiy chatda. Заказ — в личке с ботом.",
                   reply_markup=ReplyKeyboardRemove())


@router.message(Command("karta"))
async def set_card(m: Message):
    if str(m.from_user.id) not in ADMIN_IDS and str(m.chat.id) != ADMIN_CHAT_ID:
        return
    args = (m.text or "").split()[1:]
    digits = ""
    rest = []
    for a in args:
        if a.isdigit() and len(digits) < 16:
            digits += a
        else:
            rest.append(a)
    if not args:
        card, owner = card_now()
        await m.answer(f"💳 Сейчас: {card or 'не указана'}\n👤 {owner or '-'}\n\n"
                       "Сменить: /karta 8600 1234 5678 9012 Ism Familiya")
        return
    if len(digits) != 16:
        await m.answer("Номер карты должен быть из 16 цифр.\nПример: /karta 8600 1234 5678 9012 Ism Familiya")
        return
    card = " ".join(digits[i:i + 4] for i in range(0, 16, 4))
    owner = " ".join(rest)
    set_setting("card", card)
    set_setting("card_owner", owner)
    await m.answer(f"✅ Карта сохранена:\n💳 {card}\n👤 {owner or '-'}")


@router.message(F.chat.type == "private", F.text.in_(btn_texts("m_lang")))
async def change_lang(m: Message):
    await m.answer("Tilni tanlang / Выберите язык:",
                   reply_markup=ik([[("🇺🇿 O'zbekcha", "lang:uz"), ("🇷🇺 Русский", "lang:ru")]]))


# Чек оплаты (фото) -> в группу
@router.message(F.photo, F.chat.type == "private")
async def check_photo(m: Message, bot: Bot):
    cl = get_client(m.from_user.id)
    if not cl or not ADMIN_CHAT_ID:
        return
    await bot.send_photo(ADMIN_CHAT_ID, m.photo[-1].file_id,
                         caption=f"💳 Чек от {cl['name']} {cl['phone']}")
    await m.answer(T[cl["lang"]]["check_ok"])


# Отчёт для владельца: /otchet в группе
@router.message(Command("otchet"))
async def report(m: Message):
    if not is_staff(m):
        return
    today = datetime.now().strftime("%d.%m")
    with db() as c:
        rows = c.execute("SELECT * FROM orders WHERE created LIKE ?", (today + "%",)).fetchall()
    done = [r for r in rows if r["status"] == "done"]
    water = sum(r["qty"] for r in done if r["item"] == "water")
    total = sum(r["total"] for r in done)
    day = datetime.now().strftime("%Y-%m-%d")
    with db() as c:
        ag = c.execute("SELECT COALESCE(agent_name,'-') a, COUNT(*) n, SUM(qty) q, SUM(COALESCE(empties,0)) e, "
                       "SUM(CASE WHEN pay='cash' THEN total ELSE 0 END) cash, "
                       "SUM(CASE WHEN pay='card' THEN total ELSE 0 END) card "
                       "FROM orders WHERE status='done' AND done_ts LIKE ? GROUP BY agent_id ORDER BY n DESC",
                       (day + "%",)).fetchall()
        rt = c.execute("SELECT AVG(rating) FROM orders WHERE rating IS NOT NULL AND done_ts LIKE ?",
                       (day + "%",)).fetchone()[0]
    txt = (f"📊 Отчёт за {today}\nВсего заказов: {len(rows)}\nДоставлено: {len(done)}\n"
           f"Вода: {water} шт\nСумма: {money(total)} сум")
    if rt:
        txt += f"\nСредняя оценка: {rt:.1f} ⭐"
    if ag:
        txt += "\n\n👥 ПО АГЕНТАМ (доставлено сегодня):"
        for a in ag:
            txt += (f"\n• {a['a']}: {a['n']} заказ., {a['q']} шт, пустых {a['e']}, "
                    f"наличные {money(a['cash'] or 0)} сум, карта {money(a['card'] or 0)} сум")
    await m.answer(txt)


# Узнать ID группы: /id
@router.message(Command("id"))
async def chat_id(m: Message):
    await m.answer(f"ID этого чата: {m.chat.id}")


# ---------------- ИИ (Gemini) ----------------
PENDING_NOTE = {}      # uid -> пожелание клиента из текста («завтра» и т.п.), попадёт в заказ
LAST_ALERT = {}        # oid -> время последнего «клиент ждёт», чтобы не спамить группу
# Слова «где мой заказ / когда / долго» — при статусе new всегда предупреждаем группу, что бы ни сказал ИИ
COMPLAINT_WORDS = ("долго", "где", "когда", "скоро", "жду", "ждём", "ждем", "сколько ждать", "статус",
                   "привез", "привёз", "приедет", "едет", "qachon", "qani", "kech", "kutyap", "kutayap",
                   "kutib", "kutdim", "uzoq", "keladi", "kelyapti", "olib kel", "nima bo'ldi", "holat")
ORDER_WORDS = ("заказ", "buyurtma", "suv", "вода", "воду")


def is_order_question(text):
    low = text.lower()
    if any(w in low for w in COMPLAINT_WORDS):
        return True
    # «мой заказ?», «buyurtmam?» — вопрос про заказ без слов-жалоб
    return "?" in low and any(w in low for w in ORDER_WORDS) and not re.search(r"\d", low)


async def gemini(system, user_text, json_mode=False, timeout=40):
    """Ответ Gemini или None, если ключа нет / лимит / ошибка — тогда бот работает как раньше."""
    if not GEMINI_KEY:
        return None
    cfg = {"responseMimeType": "application/json"} if json_mode else {}
    body = {"system_instruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user_text}]}], "generationConfig": cfg}
    for model in [GEMINI_MODEL] + [m for m in GEMINI_FALLBACK if m != GEMINI_MODEL]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={GEMINI_KEY}"
        try:
            async with aiohttp.ClientSession() as sess:
                async with sess.post(url, json=body, timeout=aiohttp.ClientTimeout(total=timeout)) as r:
                    data = await r.json()
                    if r.status == 200:
                        cand = data.get("candidates") or [{}]
                        return "".join(p.get("text", "") for p in cand[0].get("content", {}).get("parts", []))
                    logging.warning("Gemini %s: %s %s", model, r.status,
                                    str(data.get("error", {}).get("message", ""))[:150])
        except Exception as e:
            logging.warning("Gemini %s недоступен: %s", model, e)
    return None


def client_context(uid):
    cl = get_client(uid)
    with db() as c:
        rows = c.execute("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 3", (uid,)).fetchall()
    card, owner = card_now()
    new_txt = "ha" if is_new_client(uid) else "yo'q"
    orders = [f"№{r['id']} {r['created']}: {r['qty']} ta suv, {r['pay']}, status={r['status']}"
              + (f", agent={r['agent_name']}" if r["agent_name"] else "") for r in rows] or ["buyurtma yo'q"]
    return (f"FIRMA: {FIRM}. Mahsulot: toza ichimlik suvi 18,9 L (19 L), 1 dona = {PRICE['water']} so'm.\n"
            f"Yetkazib berish Toshkent bo'ylab bepul. Telefonlar: {PHONE}.\n"
            f"To'lov: naqd yoki karta {card} ({owner}).\n"
            f"BONUS faqat yangi mijozlarga: 5 ta suv — mexanik pompa bepul; 10 ta suvga oldindan "
            f"karta orqali to'lov — elektr pompa sovg'a. Bu mijoz yangi: {new_txt}.\n"
            f"Mijozda bizning idishlar (tara): {(cl['tara'] if cl else 0) or 0} ta.\n"
            f"Mijozning oxirgi buyurtmalari (statuslar: new=hali hech kim olmagan, accepted=haydovchi yo'lda, "
            f"done=yetkazilgan, cancel=bekor):\n" + "\n".join(orders))


AI_SYSTEM = """Sen suv yetkazib berish firmasining Telegram-botidagi yordamchisan.
MUHIM: javob tili = mijoz xabarining tili. Mijoz ruscha yozsa — FAQAT ruscha javob ber, o'zbekcha yozsa — o'zbekcha.
(Отвечай на том же языке, на котором написано сообщение клиента: по-русски на русское.)
Qisqa (1-3 gap), xushmuomala javob ber.
FAQAT quyidagi ma'lumotlarga tayan. Hech narsani o'ylab topma: yetkazib berish vaqtini, chegirmani,
boshqa mahsulotlarni va'da qilma. Bilmasang — telefon raqamiga qo'ng'iroq qilishni tavsiya qil.
Buyurtma bo'lsa, aniq vaqt va'da qilma: "buyurtma haydovchilarga yuboriladi" de.

Faqat JSON qaytar:
{"intent": "order" | "complaint" | "question" | "other",
 "qty": son yoki null (mijoz nechta suv xohlaydi, faqat buyurtma bo'lsa),
 "pay": "cash" | "card" | null,
 "note": mijozning vaqt/manzil haqidagi qo'shimcha istagi (masalan "ertaga ertalab") yoki null,
 "reply": "mijozga javob matni"}
complaint = mijoz kutib qolganidan, kechikishdan shikoyat qilyapti yoki buyurtmasi qayerdaligini so'rayapti.
"""


@router.message(F.chat.type == "private", F.text, ~F.text.startswith("/"))
async def ai_chat(m: Message, bot: Bot, state: FSMContext):
    if await state.get_state():
        return   # клиент в регистрации — не мешаем
    uid = m.from_user.id
    cl = get_client(uid)
    if not cl or not cl["lat"]:
        await m.answer(T["uz"]["need_start"] + "\n" + T["ru"]["need_start"])
        return
    lang = cl["lang"] or "uz"
    text = (m.text or "")[:500]
    await bot.send_chat_action(m.chat.id, "typing")
    raw = await gemini(AI_SYSTEM + "\n\nMA'LUMOTLAR:\n" + client_context(uid), text, json_mode=True)
    res = {}
    if raw:
        try:
            res = json.loads(raw.strip().strip("`").removeprefix("json"))
        except Exception:
            res = {}
    intent = res.get("intent") or "other"
    # Слова-жалобы сильнее ИИ: если это не новый заказ текстом — считаем вопросом про заказ
    if intent != "order" and is_order_question(text):
        intent = "complaint"
    elif intent == "order" and is_order_question(text) and not res.get("qty"):
        intent = "complaint"
    reply = (res.get("reply") or "").strip()[:1000]

    last = last_order(uid)
    if intent == "complaint":
        if last and last["status"] == "new":
            if not reply:
                reply = ("Kutib qolganingiz uchun uzr! Buyurtmangizni haydovchilarga qayta eslatdik."
                         if lang == "uz" else "Извините за ожидание! Мы ещё раз напомнили водителям о вашем заказе.")
            now = time.time()
            if ADMIN_CHAT_ID and now - LAST_ALERT.get(last["id"], 0) > 600:
                LAST_ALERT[last["id"]] = now
                try:
                    await bot.send_message(ADMIN_CHAT_ID,
                                           f"⏰ КЛИЕНТ ЖДЁТ! Заказ №{last['id']} ({last['created']}, {last['qty']} шт) "
                                           f"— срочно взять!\n👤 {cl['name']}  📱 {cl['phone']}\n💬 «{text[:200]}»")
                except Exception as e:
                    logging.error("Не смог написать в группу: %s", e)
        elif last and last["status"] == "accepted" and not reply:
            reply = (f"Buyurtma №{last['id']} haydovchida, u yo'lda 🚚" if lang == "uz"
                     else f"Заказ №{last['id']} у водителя, он в пути 🚚")

    qty = res.get("qty")
    if intent == "order" and isinstance(qty, int) and 1 <= qty <= 50:
        if res.get("note"):
            PENDING_NOTE[uid] = str(res["note"])[:200]
        if reply:
            await m.answer(reply)
        pay = res.get("pay")
        if pay in ("cash", "card"):
            t, kb = confirm_view(uid, "water", qty, pay)
            await m.answer(t, reply_markup=kb)
        else:
            await m.answer(T[lang]["pay"], reply_markup=ik([[
                (T[lang]["cash"], f"p:water:{qty}:cash"), (T[lang]["card"], f"p:water:{qty}:card")]]))
        return

    if not reply:
        reply = ("Buyurtma uchun pastdagi tugmalardan foydalaning 👇\n☎️ " if lang == "uz"
                 else "Для заказа используйте кнопки ниже 👇\n☎️ ") + (PHONE or "")
    await m.answer(reply, reply_markup=menu(lang))


# Анализ базы клиентов для владельца: /analiz
@router.message(Command("analiz"))
async def analiz(m: Message, bot: Bot):
    if not is_staff(m):
        return
    now = datetime.now()
    stats = []
    with db() as c:
        for cl in c.execute("SELECT * FROM clients").fetchall():
            rows = c.execute("SELECT * FROM orders WHERE user_id=? AND status!='cancel' ORDER BY id",
                             (cl["user_id"],)).fetchall()
            if not rows:
                continue
            ts = [datetime.fromisoformat(r["created_ts"]) for r in rows if r["created_ts"]]
            days = (now - ts[-1]).days if ts else None
            gaps = [(b - a).days for a, b in zip(ts, ts[1:]) if (b - a).days > 0]
            avg = round(sum(gaps) / len(gaps), 1) if gaps else None
            rated = [r["rating"] for r in rows if r["rating"]]
            stats.append({"n": len(stats) + 1, "ism": cl["name"], "tel": cl["phone"], "buyurtmalar": len(rows),
                          "jami_suv": sum(r["qty"] for r in rows), "oxirgisi_kun_oldin": days,
                          "odatiy_interval_kun": avg, "tara": cl["tara"] or 0,
                          "baho": round(sum(rated) / len(rated), 1) if rated else None})
    if not stats:
        await m.answer("Пока нет клиентов с заказами.")
        return
    await bot.send_chat_action(m.chat.id, "typing")
    # В ИИ отправляем без телефонов — только номер клиента в списке
    safe = [{k: v for k, v in s_.items() if k != "tel"} for s_ in stats]
    ans = await gemini(
        "Ты аналитик службы доставки воды. По данным клиентов напиши владельцу КОРОТКИЙ отчёт на русском "
        "(до 15 строк, без markdown-звёздочек): 1) кто давно не заказывал (дольше обычного интервала) — "
        "кому позвонить/напомнить; 2) лучшие клиенты; 3) у кого много нашей тары; 4) 1-2 совета. "
        "Клиентов называй как «#номер Имя». Ничего не выдумывай.",
        json.dumps(safe, ensure_ascii=False), timeout=60)
    phones = "\n".join(f"#{s_['n']} {s_['ism']} — {s_['tel']}" for s_ in stats[:50])
    if not ans:
        lines = [f"#{s_['n']} {s_['ism']}: заказов {s_['buyurtmalar']}, последний {s_['oxirgisi_kun_oldin']} дн. "
                 f"назад, тара {s_['tara']}" for s_ in sorted(stats, key=lambda x: -(x['oxirgisi_kun_oldin'] or 0))]
        ans = "ИИ сейчас недоступен, вот данные:\n" + "\n".join(lines[:40])
    await m.answer(("📊 АНАЛИЗ КЛИЕНТОВ\n\n" + ans.replace("**", ""))[:4000])
    await m.answer("📱 Телефоны:\n" + phones[:3900])


# ---------------- НАПОМИНАНИЯ ----------------
def due_clients(now):
    """Клиенты, у которых вода, скорее всего, заканчивается (по среднему интервалу заказов)."""
    out = []
    with db() as c:
        cls = c.execute("SELECT * FROM clients").fetchall()
        for cl in cls:
            ts = [datetime.fromisoformat(r[0]) for r in c.execute(
                "SELECT created_ts FROM orders WHERE user_id=? AND status!='cancel' AND created_ts IS NOT NULL "
                "ORDER BY id", (cl["user_id"],))]
            if len(ts) < 2:
                continue
            gaps = [(b - a).total_seconds() for a, b in zip(ts, ts[1:]) if (b - a).total_seconds() > 6 * 3600]
            if not gaps:
                continue
            avg = timedelta(seconds=sum(gaps[-5:]) / len(gaps[-5:]))
            avg = max(avg, timedelta(days=2))
            last = ts[-1]
            if now - last < avg * 0.9 or now - last > avg * 3:
                continue
            if cl["remind_ts"] and datetime.fromisoformat(cl["remind_ts"]) > last:
                continue   # уже напоминали после последнего заказа
            out.append(cl)
    return out


async def reminder_loop(bot):
    while True:
        try:
            now = datetime.now()
            if 9 <= now.hour < 20:
                for cl in due_clients(now):
                    o = last_order(cl["user_id"])
                    if not o or o["status"] in ("new", "accepted"):
                        continue
                    lang = cl["lang"] or "uz"
                    try:
                        await bot.send_message(cl["user_id"], T[lang]["remind"].format(
                            name=T[lang][o["item"]], qty=o["qty"]),
                            reply_markup=ik([[(T[lang]["remind_btn"], "repeat")]]))
                    except Exception as e:
                        logging.warning("Напоминание %s не ушло: %s", cl["user_id"], e)
                    with db() as c:
                        c.execute("UPDATE clients SET remind_ts=? WHERE user_id=?",
                                  (now.isoformat(timespec="minutes"), cl["user_id"]))
        except Exception as e:
            logging.error("Ошибка напоминаний: %s", e)
        await asyncio.sleep(1800)


async def main():
    logging.basicConfig(level=logging.INFO)
    if not TOKEN:
        print("ОШИБКА: вставь токен в bot.env после TELEGRAM_TOKEN=")
        return
    init_db()
    bot = Bot(TOKEN)
    dp = Dispatcher()
    dp.include_router(router)
    # Имя и описание бота = название фирмы (из FIRM_NAME в bot.env)
    try:
        me = await bot.get_my_name()
        if me.name != FIRM:
            await bot.set_my_name(name=FIRM)
        await bot.set_my_short_description(
            short_description=f"💧 {FIRM} — toza ichimlik suvi 18,9 L. Toshkent bo'ylab yetkazib berish bepul.")
    except Exception as e:
        logging.warning("Не смог поменять имя бота: %s", e)
    if ADMIN_CHAT_ID.startswith("-") and get_setting("kb_removed") != ADMIN_CHAT_ID:
        try:
            await bot.send_message(ADMIN_CHAT_ID, "🟢 Suv bot: buyurtmalar shu guruhga keladi.\n"
                                   "Заказы приходят сюда. Команды: /zakazy  /otchet",
                                   reply_markup=ReplyKeyboardRemove())
            set_setting("kb_removed", ADMIN_CHAT_ID)
        except Exception as e:
            logging.warning("Не смог написать в группу: %s", e)
    # Кнопка «Меню» с командами: в группе агентов — команды агентов, в личке — только /start
    try:
        if ADMIN_CHAT_ID:
            await bot.set_my_commands([
                BotCommand(command="zakazy", description="Ochiq buyurtmalar / Открытые заказы"),
                BotCommand(command="otchet", description="Kunlik hisobot / Отчёт за день по агентам"),
                BotCommand(command="analiz", description="Mijozlar tahlili / Анализ клиентов"),
            ], scope=BotCommandScopeChat(chat_id=int(ADMIN_CHAT_ID)))
        await bot.set_my_commands([BotCommand(command="start", description="Boshlash / Начать")],
                                  scope=BotCommandScopeAllPrivateChats())
    except Exception as e:
        logging.warning("Не смог поставить меню команд: %s", e)
    asyncio.create_task(reminder_loop(bot))
    print("ИИ Gemini:", "включён" if GEMINI_KEY else "выключен (нет GEMINI_KEY в bot.env)")
    print("Бот воды запущен. Не закрывай это окно.")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
