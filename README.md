# Suv bot — free Telegram water delivery bot

Free, open-source Telegram bot template for drinking water (19 L) and gas delivery businesses. Built with Python and aiogram 3. Languages: Uzbek and Russian.

![Demo](demo.png)

*Illustration of the bot flow / Пример интерфейса бота*

**Features:** customer registration (language, phone, location), ordering in a few taps, repeat last order, orders sent to a courier group with map and status buttons, card payment with receipt photo, `/karta` command to change the card, reminders, optional AI replies via Google Gemini.

**Quick start:** `pip install -r requirements.txt`, copy `bot.env.example` to `bot.env`, fill in your @BotFather token and settings, run `python bot.py`.

---

# Suv bot — бесплатный Telegram-бот для доставки воды

Готовый шаблон Telegram-бота для фирм доставки питьевой воды (19 л) и газа. Работает на узбекском и русском.

## Что умеет
- Регистрация клиента: язык, телефон, локация
- Заказ воды в пару нажатий, повтор прошлого заказа
- Заказы сразу приходят в группу курьеров с картой и кнопками статуса
- Оплата на карту: клиент присылает чек, владелец меняет карту командой `/karta`
- Напоминания и уведомления о незакрытых заказах
- ИИ-ответы клиентам (Google Gemini, необязательно)

## Как запустить
1. Установите Python 3.10+.
2. `pip install -r requirements.txt`
3. Скопируйте `bot.env.example` в `bot.env` и впишите токен от @BotFather, id группы, цены и карту.
4. `python bot.py` (на Windows — `start_bot.bat`).

---

# Suv bot — suv yetkazib berish uchun bepul Telegram-bot

Ichimlik suvi (19 L) va gaz yetkazib beruvchi firmalar uchun tayyor shablon. O'zbek va rus tillarida ishlaydi.

**Ishga tushirish:** `pip install -r requirements.txt`, `bot.env.example` faylini `bot.env` deb nusxalang, token va sozlamalarni yozing, keyin `python bot.py`.

Muallif: ITmarkaz. Litsenziya: MIT.
