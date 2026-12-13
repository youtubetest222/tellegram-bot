import asyncio
import base64
from datetime import date, timedelta
import html
import os
import aiohttp
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton, Update
 
TOKEN = os.environ["BOT_TOKEN"]
SECRET = os.environ["WEBHOOK_SECRET"]
BASE_URL = os.environ["RENDER_EXTERNAL_URL"]
 
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
 
MOS_TOKEN_URL = (
    "https://school.mos.ru/?backUrl=https%3A%2F%2Fschool.mos.ru%2Fv2%2Ftoken%2Frefresh%3FroleId%3D1%26subsystem%3D2"
)
 
DAY_NAMES = [
    "Понедельник",
    "Вторник",
    "Среда",
    "Четверг",
    "Пятница",
    "Суббота",
]
 
DAY_MAP = {
    "пн": 0, "понедельник": 0,
    "вт": 1, "вторник": 1,
    "ср": 2, "среда": 2,
    "чт": 3, "четверг": 3,
    "пт": 4, "пятница": 4,
    "сб": 5, "суббота": 5,
}
 
bot = Bot(token=TOKEN)
dp = Dispatcher()
 
active_timers: dict[int, asyncio.Task] = {}
check_mode_users: set[int] = set()
awaiting_token_users: set[int] = set()
logged_in_users: set[int] = set()
user_screen: dict[int, str] = {}
user_week_offset: dict[int, int] = {}
# {user_id: {week_offset: {day_idx: [task_str, ...]}}}
user_schedule: dict[int, dict[int, dict[int, list[str]]]] = {}
 
menu = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="Профиль"), KeyboardButton(text="Таймер")],
        [KeyboardButton(text="МЭШ / Моя школа / Колледж")],
        [
            KeyboardButton(text="Учи.ру"),
            KeyboardButton(text="Skysmart"),
            KeyboardButton(text="ЯКласс"),
            KeyboardButton(text="ЦУ"),
        ],
    ],
    resize_keyboard=True,
)
 
platform_submenu = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="Поиск по тексту / скрину")],
        [KeyboardButton(text="Поиск по названию теста")],
        [KeyboardButton(text="Войти в боте")],
        [KeyboardButton(text="Назад")],
    ],
    resize_keyboard=True,
)
 
region_menu = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="Москва")],
        [KeyboardButton(text="Назад")],
    ],
    resize_keyboard=True,
)
 
token_method_menu = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="Войти по токену")],
        [KeyboardButton(text="Назад")],
    ],
    resize_keyboard=True,
)
 
back_only_menu = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="Назад")],
    ],
    resize_keyboard=True,
)
 
SOLVE_INSTRUCTION = (
    "Ты школьный ИИ-помощник для подготовки и самопроверки заданий "
    "(МЭШ, Моя школа, Учи.ру, Skysmart, ЯКласс, ЦУ). "
    "Решай задачи по шагам, придерживаясь стандартного школьного оформления: "
    "1) Краткое условие / Дано (если уместно). "
    "2) Подробное пошаговое решение с понятными пояснениями. "
    "3) Итоговый ответ в конце. "
    "Пиши понятно и аккуратно."
)
 
CHECK_INSTRUCTION = (
    "Ты строгий и внимательный репетитор для самопроверки перед сдачей работы. "
    "Пользователь присылает условие задания и свой вариант ответа или ход решения. "
    "Проверь ответ: "
    "1) Укажи, верен ли ответ или где именно допущена ошибка/неточность. "
    "2) Объясни правильную логику и вычисления по шагам. "
    "3) Дай финальный проверенный ответ."
)
 
def build_auth_prompt_text() -> str:
    safe_url = html.escape(MOS_TOKEN_URL, quote=True)
    return (
        "<b>Авторизация в МЭШ</b>\n\n"
        "Для входа в раздел расписания нужно:\n"
        f'1. При необходимости открыть <a href="{safe_url}">ссылку</a> в браузере\n'
        "2. Отправить следующим сообщением подтверждение/текст для перехода к расписанию\n\n"
        "⚠️ Для входа в МЭШ обычно требуется отключить VPN."
    )
 
def get_week_bounds(week_offset: int) -> tuple[date, date]:
    today = date.today()
    monday = today - timedelta(days=today.weekday()) + timedelta(weeks=week_offset)
    saturday = monday + timedelta(days=5)
    return monday, saturday
 
def format_week_header(week_offset: int) -> tuple[str, str]:
    monday, saturday = get_week_bounds(week_offset)
    span = f"{monday.strftime('%d.%m')}-{saturday.strftime('%d.%m')}"
    if week_offset == 0:
        label = "текущая"
    elif week_offset == 1:
        label = "следующая"
    elif week_offset == -1:
        label = "прошлая"
    elif week_offset > 1:
        label = f"+{week_offset} нед."
    else:
        label = f"{week_offset} нед."
    return f"Неделя {span} ({label})", span
 
def get_user_week_tasks(user_id: int, week_offset: int) -> dict[int, list[str]]:
    by_user = user_schedule.setdefault(user_id, {})
    if week_offset not in by_user:
        by_user[week_offset] = {i: [] for i in range(6)}
    return by_user[week_offset]
 
def build_schedule_keyboard(user_id: int, week_offset: int) -> ReplyKeyboardMarkup:
    _, span = format_week_header(week_offset)
    week_tasks = get_user_week_tasks(user_id, week_offset)
    day_rows = []
    for idx, day_name in enumerate(DAY_NAMES):
        cnt = len(week_tasks.get(idx, []))
        day_rows.append([KeyboardButton(text=f"{day_name} ({cnt})")])
 
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="⏮"),
                KeyboardButton(text=span),
                KeyboardButton(text="⏭"),
            ],
            *day_rows,
            [
                KeyboardButton(text="◀ Назад"),
                KeyboardButton(text="⚙ Настройки"),
            ],
        ],
        resize_keyboard=True,
    )
 
async def send_schedule_message(message: Message, uid: int, week_offset: int):
    header, _ = format_week_header(week_offset)
    user_screen[uid] = "schedule"
    await message.answer(
        f"📅 <b>{html.escape(header)}</b>\n"
        "Прямое подключение к закрытому API МЭШ не используется, поэтому веди здесь свой актуальный список заданий:\n"
        "• Добавить: <code>/addtask пн Математика, № 15</code>\n"
        "• Удалить по номеру: <code>/deltask пн 1</code>\n"
        "• Очистить день: <code>/clearday пн</code>\n"
        "Выбери день ниже или сразу пришли текст / скрин задания для разбора.",
        parse_mode="HTML",
        reply_markup=build_schedule_keyboard(uid, week_offset),
    )
 
def build_platform_message(platform_name: str) -> str:
    safe_name = html.escape(platform_name)
    return (
        f"<b>{safe_name}</b>\n\n"
        "✍️ <b>Доступен разбор заданий по тексту и скринам:</b>\n\n"
        "• <b>По ссылке на тест</b> — открой тест в браузере, скопируй ссылку или прикрепи скрин/текст задания\n\n"
        "• <b>По тексту или скрину задания</b> — отправь боту текст или скрин одного задания целиком\n\n"
        "• <b>По названию теста</b> — скопируй название теста из дневника (если обрезано — без точек в конце) "
        "и пришли боту вместе с предметом, темой или текстом заданий\n\n"
        "💡 <b>Дополнительно в боте:</b>\n"
        "• <code>/timer &lt;минуты&gt; [вопросы]</code> — таймер с расчётом темпа для прохождения теста\n"
        "• <code>/check</code> — проверка твоих ответов перед отправкой"
    )
 
async def ask_gemini(
    user_text: str,
    image_base64: str | None = None,
    system_instruction: str = SOLVE_INSTRUCTION,
) -> str:
    if not GEMINI_API_KEY:
        return (
            "⚠️ Не задан ключ GEMINI_API_KEY в переменных окружения Render.\n"
            "Получи ключ в Google AI Studio и добавь его в Environment."
        )
 
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"
    )
 
    parts = []
    if image_base64:
        parts.append(
            {
                "inline_data": {
                    "mime_type": "image/jpeg",
                    "data": image_base64,
                }
            }
        )
    parts.append(
        {
            "text": user_text
            if user_text
            else "Разбери задание с изображения по шагам в школьном оформлении."
        }
    )
 
    payload = {
        "system_instruction": {"parts": [{"text": system_instruction}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {"temperature": 0.2},
    }
 
    timeout = aiohttp.ClientTimeout(total=60)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(url, json=payload) as resp:
            if resp.status != 200:
                err = await resp.text()
                return f"❌ Ошибка Gemini API ({resp.status}): {err[:300]}"
            data = await resp.json()
            try:
                return data["candidates"][0]["content"]["parts"][0]["text"]
            except (KeyError, IndexError):
                return "⚠️ Не удалось прочитать ответ модели."
 
async def send_long_message(message: Message, text: str):
    chunk_size = 4000
    for i in range(0, len(text), chunk_size):
        await message.answer(text[i : i + chunk_size])
 
async def run_test_timer(chat_id: int, user_id: int, minutes: int, questions: int | None):
    total_seconds = minutes * 60
    try:
        if total_seconds >= 120:
            half = total_seconds // 2
            await asyncio.sleep(half)
            rem_min = max(1, round((total_seconds - half) / 60))
            await bot.send_message(
                chat_id,
                f"⏱ <b>Половина времени прошла!</b> Осталось примерно <b>{rem_min} мин</b>. "
                f"Не застревай на сложных вопросах — отметь их и вернись позже.",
                parse_mode="HTML",
            )
            await asyncio.sleep(total_seconds - half)
        else:
            await asyncio.sleep(total_seconds)
 
        await bot.send_message(
            chat_id,
            f"⏰ <b>Время вышло ({minutes} мин)!</b>\n"
            f"Если ещё не всё проверил — используй <code>/check</code>, чтобы сверить свои ответы перед отправкой.",
            parse_mode="HTML",
        )
    except asyncio.CancelledError:
        pass
    finally:
        if active_timers.get(user_id) is asyncio.current_task():
            active_timers.pop(user_id, None)
 
@dp.message(CommandStart())
async def start(message: Message):
    uid = message.from_user.id
    user_screen[uid] = "main"
    awaiting_token_users.discard(uid)
    await message.answer(
        "👋 <b>Привет! Я учебный ИИ-помощник на базе Gemini.</b>\n\n"
        "Что я умею:\n"
        "• Разбирать задания по <b>фото</b> или <b>тексту</b> с пошаговым оформлением.\n"
        "• Запускать <b>таймер теста</b> с расчётом темпа: <code>/timer 15</code> или <code>/timer 15 10</code>.\n"
        "• Переключаться в режим <b>самопроверки перед отправкой</b>: <code>/check</code>.\n\n"
        "Выбери платформу в меню или просто пришли задание 👇",
        parse_mode="HTML",
        reply_markup=menu,
    )
 
@dp.message(Command("help"))
async def help_command(message: Message):
    await message.answer(
        "📌 <b>Команды и возможности:</b>\n"
        "• <code>/timer 20</code> — запустить таймер на 20 минут.\n"
        "• <code>/timer 20 8</code> — таймер на 20 минут с расчётом темпа на 8 вопросов.\n"
        "• <code>/timer_stop</code> — остановить активный таймер.\n"
        "• <code>/check</code> — включить/выключить режим проверки твоих ответов перед отправкой.\n"
        "• <code>/addtask пн Алгебра, №12</code> — добавить задание в расписание выбранной недели.\n"
        "• <code>/deltask пн 1</code> — удалить задание под номером 1.\n"
        "• <code>/clearday пн</code> — очистить все задания за день.\n"
        "• Фото или текст задачи — пошаговый разбор и объяснение.",
        parse_mode="HTML",
        reply_markup=menu,
    )
 
@dp.message(Command("addtask"))
async def add_task_command(message: Message):
    parts = (message.text or "").split(maxsplit=2)
    if len(parts) < 3 or parts[1].lower() not in DAY_MAP:
        await message.answer(
            "➕ <b>Добавление задания в расписание:</b>\n"
            "<code>/addtask пн Математика, параграф 12 № 5</code>",
            parse_mode="HTML",
        )
        return
 
    uid = message.from_user.id
    day_idx = DAY_MAP[parts[1].lower()]
    task_text = parts[2].strip()
    week_off = user_week_offset.get(uid, 0)
    week_tasks = get_user_week_tasks(uid, week_off)
    week_tasks[day_idx].append(task_text)
 
    header, _ = format_week_header(week_off)
    await message.answer(
        f"✅ Добавлено в <b>{DAY_NAMES[day_idx]}</b> ({html.escape(header)}):\n"
        f"• {html.escape(task_text)}",
        parse_mode="HTML",
        reply_markup=build_schedule_keyboard(uid, week_off),
    )
 
@dp.message(Command("deltask"))
async def del_task_command(message: Message):
    parts = (message.text or "").split()
    if len(parts) < 3 or parts[1].lower() not in DAY_MAP:
        await message.answer(
            "🗑 <b>Удаление задания по номеру:</b>\n"
            "<code>/deltask пн 1</code>",
            parse_mode="HTML",
        )
        return
 
    try:
        task_num = int(parts[2])
    except ValueError:
        await message.answer("⚠️ Номер задания должен быть целым числом, например: <code>/deltask пн 1</code>", parse_mode="HTML")
        return
 
    uid = message.from_user.id
    day_idx = DAY_MAP[parts[1].lower()]
    week_off = user_week_offset.get(uid, 0)
    day_tasks = get_user_week_tasks(uid, week_off)[day_idx]
 
    if task_num < 1 or task_num > len(day_tasks):
        await message.answer(f"⚠️ В разделе <b>{DAY_NAMES[day_idx]}</b> нет задания с номером {task_num}.", parse_mode="HTML")
        return
 
    removed = day_tasks.pop(task_num - 1)
    header, _ = format_week_header(week_off)
    await message.answer(
        f"🗑 Удалено из <b>{DAY_NAMES[day_idx]}</b> ({html.escape(header)}):\n"
        f"• {html.escape(removed)}",
        parse_mode="HTML",
        reply_markup=build_schedule_keyboard(uid, week_off),
    )
 
@dp.message(Command("clearday"))
async def clear_day_command(message: Message):
    parts = (message.text or "").split()
    if len(parts) < 2 or parts[1].lower() not in DAY_MAP:
        await message.answer(
            "🧹 <b>Очистка заданий за день:</b>\n"
            "<code>/clearday пн</code>",
            parse_mode="HTML",
        )
        return
 
    uid = message.from_user.id
    day_idx = DAY_MAP[parts[1].lower()]
    week_off = user_week_offset.get(uid, 0)
    get_user_week_tasks(uid, week_off)[day_idx].clear()
    header, _ = format_week_header(week_off)
 
    await message.answer(
        f"🧹 Задания на <b>{DAY_NAMES[day_idx]}</b> ({html.escape(header)}) очищены.",
        parse_mode="HTML",
        reply_markup=build_schedule_keyboard(uid, week_off),
    )
 
@dp.message(Command("timer"))
async def timer_command(message: Message):
    parts = (message.text or "").split()
    if len(parts) < 2:
        await message.answer(
            "⏱ <b>Формат команды:</b>\n"
            "<code>/timer &lt;минуты&gt; [кол-во_вопросов]</code>\n\n"
            "Пример: <code>/timer 15 10</code> (15 минут на 10 вопросов).",
            parse_mode="HTML",
        )
        return
 
    try:
        minutes = int(parts[1])
        questions = int(parts[2]) if len(parts) >= 3 else None
    except ValueError:
        await message.answer(
            "⚠️ Укажи длительность и количество вопросов целыми числами, например: <code>/timer 15 10</code>",
            parse_mode="HTML",
        )
        return
 
    if minutes < 1 or minutes > 240:
        await message.answer("⚠️ Длительность таймера должна быть от 1 до 240 минут.")
        return
 
    if questions is not None and (questions < 1 or questions > 200):
        await message.answer("⚠️ Количество вопросов должно быть от 1 до 200.")
        return
 
    user_id = message.from_user.id
    old_task = active_timers.pop(user_id, None)
    if old_task and not old_task.done():
        old_task.cancel()
 
    pace_line = ""
    if questions:
        sec_per_q = (minutes * 60) / questions
        if sec_per_q >= 60:
            pace_line = f"\n📊 Рекомендуемый темп: <b>~{sec_per_q / 60:.1f} мин</b> на вопрос."
        else:
            pace_line = f"\n📊 Рекомендуемый темп: <b>~{int(sec_per_q)} сек</b> на вопрос."
 
    task = asyncio.create_task(run_test_timer(message.chat.id, user_id, minutes, questions))
    active_timers[user_id] = task
 
    await message.answer(
        f"✅ Таймер запущен на <b>{minutes} мин</b>.{pace_line}\n"
        f"Остановить: <code>/timer_stop</code>",
        parse_mode="HTML",
    )
 
@dp.message(Command("timer_stop"))
async def timer_stop_command(message: Message):
    user_id = message.from_user.id
    old_task = active_timers.pop(user_id, None)
    if old_task and not old_task.done():
        old_task.cancel()
        await message.answer("🛑 Таймер остановлен.")
    else:
        await message.answer("ℹ️ Сейчас нет активного таймера.")
 
@dp.message(Command("check"))
async def check_mode_command(message: Message):
    user_id = message.from_user.id
    if user_id in check_mode_users:
        check_mode_users.remove(user_id)
        await message.answer(
            "📝 Режим самопроверки <b>выключен</b>. Теперь сообщения разбираются как обычные задания.",
            parse_mode="HTML",
        )
    else:
        check_mode_users.add(user_id)
        await message.answer(
            "✅ Режим самопроверки <b>включён</b>.\n"
            "Присылай условие задания и <b>свой вариант ответа</b> (текстом или фото) — "
            "я проверю его и подскажу, всё ли верно перед отправкой.\n"
            "Чтобы выйти, снова введи <code>/check</code>.",
            parse_mode="HTML",
        )
 
@dp.message(F.text == "Таймер")
async def timer_button(message: Message):
    await message.answer(
        "⏱ <b>Таймер для прохождения теста</b>\n\n"
        "Введи команду в формате:\n"
        "• <code>/timer 15</code> — на 15 минут\n"
        "• <code>/timer 20 10</code> — на 20 минут с расчётом темпа на 10 вопросов\n"
        "• <code>/timer_stop</code> — остановить таймер",
        parse_mode="HTML",
    )
 
@dp.message(F.text == "Профиль")
async def profile_btn(message: Message):
    user = message.from_user
    timer_status = "активен" if user.id in active_timers else "не запущен"
    check_status = "включён" if user.id in check_mode_users else "выключен"
    login_status = "открыт" if user.id in logged_in_users else "не открывался"
    await message.answer(
        f"👤 <b>Профиль</b>\n\n"
        f"Имя: {html.escape(user.full_name)}\n"
        f"ID: <code>{user.id}</code>\n"
        f"Модель: <code>{html.escape(GEMINI_MODEL)}</code>\n"
        f"Раздел расписания: <b>{login_status}</b>\n"
        f"Таймер: <b>{timer_status}</b>\n"
        f"Самопроверка: <b>{check_status}</b>",
        parse_mode="HTML",
    )
 
@dp.message(F.text.in_({"МЭШ / Моя школа / Колледж", "Учи.ру", "Skysmart", "ЯКласс", "ЦУ"}))
async def platform_btn(message: Message):
    uid = message.from_user.id
    user_screen[uid] = "platform"
    awaiting_token_users.discard(uid)
    await message.answer(
        build_platform_message(message.text),
        parse_mode="HTML",
        reply_markup=platform_submenu,
    )
 
@dp.message(F.text == "Поиск по тексту / скрину")
async def search_by_text_or_screenshot(message: Message):
    await message.answer(
        "🖼 <b>Поиск по тексту / скрину</b>\n\n"
        "Отправь сюда <b>скриншот одного задания целиком</b> или скопируй его текст — "
        "я разберу решение по шагам и выведу итоговый ответ.",
        parse_mode="HTML",
    )
 
@dp.message(F.text == "Поиск по названию теста")
async def search_by_test_title(message: Message):
    await message.answer(
        "🔎 <b>Поиск по названию теста</b>\n\n"
        "Скопируй название теста из дневника (если оно обрезано, копируй <b>без точек в конце</b>) "
        "и пришли боту вместе с предметом, темой или текстом конкретных заданий — "
        "помогу разобрать вопросы по шагам.",
        parse_mode="HTML",
    )
 
@dp.message(F.text == "Войти в боте")
async def login_in_bot_region(message: Message):
    uid = message.from_user.id
    user_screen[uid] = "region"
    awaiting_token_users.discard(uid)
    await message.answer(
        "<b>Регион для входа в МЭШ / Моя школа / Колледж</b>",
        parse_mode="HTML",
        reply_markup=region_menu,
    )
 
@dp.message(F.text == "Москва")
async def select_moscow_region(message: Message):
    uid = message.from_user.id
    user_screen[uid] = "token_menu"
    awaiting_token_users.discard(uid)
    await message.answer(
        "<b>Способы привязки</b>\n\n"
        "<b>По токену</b>\n"
        "Нажми «Войти по токену», чтобы получить ссылку и инструкцию, а затем отправь сообщение для перехода к расписанию.\n\n"
        "<b>Выберите способ:</b>",
        parse_mode="HTML",
        reply_markup=token_method_menu,
    )
 
@dp.message(F.text == "Войти по токену")
async def login_by_token_step(message: Message):
    uid = message.from_user.id
    user_screen[uid] = "token_wait"
    awaiting_token_users.add(uid)
 
    await message.answer(
        build_auth_prompt_text(),
        parse_mode="HTML",
        reply_markup=back_only_menu,
    )
 
@dp.message(F.text.in_({"⏮", "⏭"}))
async def switch_schedule_week(message: Message):
    uid = message.from_user.id
    current_off = user_week_offset.get(uid, 0)
    new_off = current_off - 1 if message.text == "⏮" else current_off + 1
    user_week_offset[uid] = new_off
    await send_schedule_message(message, uid, new_off)
 
@dp.message(F.text == "⚙ Настройки")
async def schedule_settings(message: Message):
    await message.answer(
        "⚙ <b>Настройки расписания и разбора</b>\n\n"
        "• Добавить задание: <code>/addtask пн Русский язык, упр. 14</code>\n"
        "• Удалить задание по номеру: <code>/deltask пн 1</code>\n"
        "• Очистить день: <code>/clearday пн</code>\n"
        "• Переключить неделю: кнопки <code>⏮</code> и <code>⏭</code>\n"
        "• Таймер теста: <code>/timer 15 10</code> или <code>/timer_stop</code>\n"
        "• Проверка своих ответов перед сдачей: <code>/check</code>\n\n"
        "Отправь текст или скрин нужного задания, чтобы получить пошаговый разбор через Gemini.",
        parse_mode="HTML",
    )
 
@dp.message(F.text == "◀ Назад")
async def schedule_back(message: Message):
    uid = message.from_user.id
    user_screen[uid] = "token_menu"
    await message.answer(
        "<b>Способы привязки</b>\n\n"
        "<b>Выберите способ:</b>",
        parse_mode="HTML",
        reply_markup=token_method_menu,
    )
 
@dp.message(F.text == "Назад")
async def back_navigation(message: Message):
    uid = message.from_user.id
    awaiting_token_users.discard(uid)
    current = user_screen.get(uid, "main")
 
    if current in ("region", "token_menu", "token_wait", "schedule"):
        user_screen[uid] = "platform"
        await message.answer(
            build_platform_message("МЭШ / Моя школа / Колледж"),
            parse_mode="HTML",
            reply_markup=platform_submenu,
        )
    else:
        user_screen[uid] = "main"
        await message.answer(
            "↩️ Вернулись в главное меню.",
            reply_markup=menu,
        )
 
@dp.message(F.text)
async def handle_text(message: Message):
    text = message.text.strip()
    uid = message.from_user.id
 
    if uid in awaiting_token_users:
        awaiting_token_users.discard(uid)
        logged_in_users.add(uid)
        week_off = user_week_offset.get(uid, 0)
        await message.answer(
            "📅 Раздел расписания открыт. Ниже — актуальное расписание по дням недели:",
            parse_mode="HTML",
        )
        await send_schedule_message(message, uid, week_off)
        return
 
    for idx, day_name in enumerate(DAY_NAMES):
        prefix = f"{day_name} ("
        if text.startswith(prefix) and text.endswith(")"):
            week_off = user_week_offset.get(uid, 0)
            header, _ = format_week_header(week_off)
            tasks = get_user_week_tasks(uid, week_off).get(idx, [])
            short_day = day_name[:2].lower()
            if tasks:
                items = "\n".join(f"{i + 1}. {html.escape(t)}" for i, t in enumerate(tasks))
                body = (
                    f"{items}\n\n"
                    f"Удалить: <code>/deltask {short_day} 1</code> · Очистить день: <code>/clearday {short_day}</code>\n"
                    "Пришли текст или скрин любого задания — разберу по шагам."
                )
            else:
                body = (
                    "На этот день пока ничего не добавлено.\n"
                    f"Добавить: <code>/addtask {short_day} предмет, задание</code>\n"
                    "Или просто отправь текст / скрин задания для разбора."
                )
            await message.answer(
                f"🗓 <b>{day_name}</b> — <i>{html.escape(header)}</i>\n\n{body}",
                parse_mode="HTML",
                reply_markup=build_schedule_keyboard(uid, week_off),
            )
            return
 
    if text.startswith(("http://", "https://")) and " " not in text:
        await message.answer(
            "🔗 Ссылки на закрытые задания обычно требуют авторизации, поэтому бот не откроет их напрямую.\n"
            "📸 Пришли <b>скриншот задания</b> или скопируй текст вопроса сюда!",
            parse_mode="HTML",
        )
        return
 
    is_check = uid in check_mode_users
    wait_msg = await message.answer(
        "⏳ Сверяю твой ответ..." if is_check else "⏳ Думаю над решением..."
    )
    await bot.send_chat_action(message.chat.id, "typing")
 
    instruction = CHECK_INSTRUCTION if is_check else SOLVE_INSTRUCTION
    answer = await ask_gemini(text, system_instruction=instruction)
    await wait_msg.delete()
    await send_long_message(message, answer)
 
@dp.message(F.photo)
async def handle_photo(message: Message):
    is_check = message.from_user.id in check_mode_users
    wait_msg = await message.answer(
        "⏳ Проверяю твой ответ по фото..." if is_check else "⏳ Смотрю фото и разбираю задание..."
    )
    await bot.send_chat_action(message.chat.id, "typing")
 
    photo = message.photo[-1]
    file_info = await bot.get_file(photo.file_id)
    file_bytes = await bot.download_file(file_info.file_path)
    img_b64 = base64.b64encode(file_bytes.read()).decode("utf-8")
 
    instruction = CHECK_INSTRUCTION if is_check else SOLVE_INSTRUCTION
    default_prompt = (
        "Проверь мой ответ на изображении и объясни решение."
        if is_check
        else "Разбери задание с изображения по шагам в школьном оформлении."
    )
 
    answer = await ask_gemini(
        message.caption or default_prompt,
        image_base64=img_b64,
        system_instruction=instruction,
    )
    await wait_msg.delete()
    await send_long_message(message, answer)
 
async def health(request):
    return web.Response(text="Bot is running!")
 
async def webhook(request):
    if request.headers.get("X-Telegram-Bot-Api-Secret-Token") != SECRET:
        raise web.HTTPUnauthorized()
 
    data = await request.json()
    update = Update.model_validate(data, context={"bot": bot})
    await dp.feed_update(bot, update)
    return web.Response(text="OK")
 
async def startup(app):
    await bot.set_webhook(
        f"{BASE_URL.rstrip('/')}/webhook",
        secret_token=SECRET,
    )
 
async def cleanup(app):
    for task in active_timers.values():
        if not task.done():
            task.cancel()
    active_timers.clear()
    await bot.session.close()
 
app = web.Application()
app.router.add_get("/", health)
app.router.add_post("/webhook", webhook)
app.on_startup.append(startup)
app.on_cleanup.append(cleanup)
 
if __name__ == "__main__":
    web.run_app(
        app,
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 10000)),
    )
