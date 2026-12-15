import asyncio
import base64
import logging
from typing import Any
 
from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message
 
from config import CHECK_INSTRUCTION, SOLVE_INSTRUCTION
from gemini_service import ask_gemini, send_long_message
import storage as storage_mod
 
logger = logging.getLogger("handlers")
router = Router()
 
# Хранилище режима пользователя по user_id: "solve" или "check"
user_modes: dict[int, str] = {}
 
DAYS_ALIASES: dict[str, str] = {
    "пн": "понедельник",
    "понедельник": "понедельник",
    "вт": "вторник",
    "вторник": "вторник",
    "ср": "среда",
    "среда": "среда",
    "чт": "четверг",
    "четверг": "четверг",
    "пт": "пятница",
    "пятница": "пятница",
    "сб": "суббота",
    "суббота": "суббота",
    "вс": "воскресенье",
    "воскресенье": "воскресенье",
}
 
def _get_timers_dict() -> dict[int, asyncio.Task]:
    timers = getattr(storage_mod, "active_timers", None)
    if isinstance(timers, dict):
        return timers
    fallback: dict[int, asyncio.Task] = {}
    setattr(storage_mod, "active_timers", fallback)
    return fallback
 
def _normalize_day(raw_day: str | None) -> str | None:
    if not raw_day:
        return None
    return DAYS_ALIASES.get(raw_day.strip().lower())
 
def _is_check_mode(user_id: int | None) -> bool:
    if user_id is None:
        return False
    return user_modes.get(user_id) == "check"
 
async def _extract_photo_base64(message: Message) -> str | None:
    if not message.photo or message.bot is None:
        return None
    photo = message.photo[-1]
    file = await message.bot.get_file(photo.file_id)
    if not file.file_path:
        return None
    buffer = await message.bot.download_file(file.file_path)
    if buffer is None:
        return None
    raw_bytes = buffer.read()
    if not raw_bytes:
        return None
    return base64.b64encode(raw_bytes).decode("utf-8")
 
@router.message(Command("start"))
async def cmd_start(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else 0
    user_modes[user_id] = "solve"
    await message.answer(
        "Привет! Я учебный бот-помощник.\n\n"
        "<b>Что умею:</b>\n"
        "• Отправь текст или фото задания — разберу по шагам\n"
        "• /check — переключиться в режим самопроверки твоего решения\n"
        "• /solve — вернуть обычный режим разбора заданий\n"
        "• /timer &lt;минуты&gt; — запустить таймер\n"
        "• /saveqa &lt;вопрос | ответ&gt; — сохранить вопрос и ответ в базу\n"
        "• /findqa &lt;запрос&gt; — найти ответ в локальной базе\n"
        "• /cdz [день] — показать задания ЦДЗ\n"
        "• /addcdz &lt;день&gt; &lt;задание&gt; — добавить задание ЦДЗ\n"
        "• /delcdz &lt;день&gt; &lt;номер&gt; — удалить задание ЦДЗ",
    )
 
@router.message(Command("solve"))
async def cmd_solve(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else 0
    user_modes[user_id] = "solve"
    await message.answer("Режим <b>разбора заданий</b> включён. Присылай текст или фото.")
 
@router.message(Command("check"))
async def cmd_check(message: Message, command: CommandObject) -> None:
    user_id = message.from_user.id if message.from_user else 0
    user_modes[user_id] = "check"
 
    if command.args and command.args.strip():
        thinking = await message.answer("Проверяю решение...")
        reply = await ask_gemini(
            user_text=command.args.strip(),
            system_instruction=CHECK_INSTRUCTION,
        )
        await thinking.delete()
        await send_long_message(message, reply)
        return
 
    await message.answer(
        "Режим <b>самопроверки</b> включён. Отправь свой ответ или фото решения — разберу и проверю."
    )
 
@router.message(Command("timer"))
async def cmd_timer(message: Message, command: CommandObject) -> None:
    if message.bot is None:
        return
    bot_ref = message.bot
    user_id = message.from_user.id if message.from_user else 0
    raw_arg = (command.args or "").strip()
 
    try:
        minutes = int(raw_arg)
    except ValueError:
        await message.answer("Укажи количество минут числом, например: <code>/timer 15</code>")
        return
 
    if minutes <= 0 or minutes > 300:
        await message.answer("Выбери время от <b>1</b> до <b>300</b> минут.")
        return
 
    timers = _get_timers_dict()
    prev_task = timers.get(user_id)
    if prev_task is not None and not prev_task.done():
        prev_task.cancel()
 
    async def _timer_worker(chat_id: int, uid: int, mins: int) -> None:
        try:
            await asyncio.sleep(mins * 60)
            await bot_ref.send_message(
                chat_id=chat_id,
                text=f"⏰ Время вышло! Таймер на <b>{mins} мин</b> завершён.",
            )
        except asyncio.CancelledError:
            return
        except Exception as exc:
            logger.warning("Ошибка при отправке уведомления таймера: %s", exc)
        finally:
            current_timers = _get_timers_dict()
            if current_timers.get(uid) is asyncio.current_task():
                current_timers.pop(uid, None)
 
    task = asyncio.create_task(_timer_worker(message.chat.id, user_id, minutes))
    timers[user_id] = task
    await message.answer(f"⏳ Таймер запущен на <b>{minutes} мин</b>.")
 
@router.message(Command("saveqa"))
async def cmd_saveqa(message: Message, command: CommandObject) -> None:
    raw = (command.args or "").strip()
    if "|" not in raw:
        await message.answer("Формат: <code>/saveqa вопрос | ответ</code>")
        return
 
    question, answer = [part.strip() for part in raw.split("|", 1)]
    if not question or not answer:
        await message.answer("И вопрос, и ответ должны быть непустыми.")
        return
 
    save_fn = getattr(storage_mod, "save_qa", None)
    if not callable(save_fn):
        await message.answer("⚠️ Функция сохранения в базу пока не подключена.")
        return
 
    try:
        save_fn(question, answer)
    except TypeError:
        uid = message.from_user.id if message.from_user else 0
        save_fn(uid, question, answer)
 
    await message.answer("✅ Сохранил пару вопрос-ответ в локальную базу.")
 
@router.message(Command("findqa"))
async def cmd_findqa(message: Message, command: CommandObject) -> None:
    query = (command.args or "").strip()
    if not query:
        await message.answer("Укажи слово или фразу для поиска: <code>/findqa реформы</code>")
        return
 
    find_fn = getattr(storage_mod, "find_qa", None)
    if not callable(find_fn):
        await message.answer("⚠️ Функция поиска по базе пока не подключена.")
        return
 
    try:
        matches: Any = find_fn(query)
    except TypeError:
        uid = message.from_user.id if message.from_user else 0
        matches = find_fn(uid, query)
 
    if not matches:
        await message.answer("Ничего не нашёл по этому запросу в локальной базе.")
        return
 
    lines = ["<b>Найденные записи:</b>\n"]
    for idx, item in enumerate(matches[:10], start=1):
        if isinstance(item, dict):
            q = item.get("question", "")
            a = item.get("answer", "")
        elif isinstance(item, (tuple, list)) and len(item) >= 2:
            q, a = item[0], item[1]
        else:
            q, a = str(item), ""
        lines.append(f"{idx}. <b>В:</b> {q}\n    <b>О:</b> {a}\n")
 
    await send_long_message(message, "\n".join(lines))
 
@router.message(Command("addcdz"))
async def cmd_addcdz(message: Message, command: CommandObject) -> None:
    parts = (command.args or "").strip().split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Формат: <code>/addcdz пн Параграф 7, выписать даты</code>")
        return
 
    day = _normalize_day(parts[0])
    task_text = parts[1].strip()
    if not day or not task_text:
        await message.answer("Укажи день недели (например: <code>пн</code>, <code>вт</code>, <code>ср</code>) и текст задания.")
        return
 
    add_fn = getattr(storage_mod, "add_cdz_task", None)
    if not callable(add_fn):
        await message.answer("⚠️ Функция добавления ЦДЗ пока не подключена.")
        return
 
    try:
        add_fn(day, task_text)
    except TypeError:
        uid = message.from_user.id if message.from_user else 0
        add_fn(uid, day, task_text)
 
    await message.answer(f"📌 Добавил задание на <b>{day}</b>: {task_text}")
 
@router.message(Command("cdz"))
async def cmd_cdz(message: Message, command: CommandObject) -> None:
    raw_day = (command.args or "").strip()
    day = _normalize_day(raw_day) if raw_day else None
 
    if raw_day and not day:
        await message.answer("Не понял день недели. Пример: <code>/cdz пн</code> или просто <code>/cdz</code>")
        return
 
    get_fn = getattr(storage_mod, "get_cdz_tasks", None)
    if not callable(get_fn):
        await message.answer("⚠️ Просмотр заданий ЦДЗ пока не подключён.")
        return
 
    try:
        data: Any = get_fn(day)
    except TypeError:
        uid = message.from_user.id if message.from_user else 0
        data = get_fn(uid, day)
 
    if day:
        tasks = data if isinstance(data, list) else (data.get(day, []) if isinstance(data, dict) else [])
        if not tasks:
            await message.answer(f"На <b>{day}</b> заданий ЦДЗ пока нет.")
            return
        formatted = "\n".join(f"{i + 1}. {t}" for i, t in enumerate(tasks))
        await message.answer(f"<b>ЦДЗ на {day}:</b>\n{formatted}")
        return
 
    if not data:
        await message.answer("Список заданий ЦДЗ пока пуст.")
        return
 
    lines = ["<b>Задания ЦДЗ:</b>\n"]
    if isinstance(data, dict):
        for d_name, d_tasks in data.items():
            if d_tasks:
                lines.append(f"<b>{d_name}:</b>")
                for i, t in enumerate(d_tasks, start=1):
                    lines.append(f"  {i}. {t}")
                lines.append("")
    elif isinstance(data, list):
        for i, t in enumerate(data, start=1):
            lines.append(f"{i}. {t}")
 
    await send_long_message(message, "\n".join(lines).strip())
 
@router.message(Command("delcdz"))
async def cmd_delcdz(message: Message, command: CommandObject) -> None:
    parts = (command.args or "").strip().split()
    if len(parts) < 2:
        await message.answer("Формат: <code>/delcdz пн 1</code>")
        return
 
    day = _normalize_day(parts[0])
    if not day:
        await message.answer("Неверный день недели. Пример: <code>/delcdz пн 1</code>")
        return
 
    try:
        idx = int(parts[1]) - 1
    except ValueError:
        await message.answer("Номер задания должен быть числом, например: <code>/delcdz пн 1</code>")
        return
 
    if idx < 0:
        await message.answer("Номер задания начинается с <b>1</b>.")
        return
 
    remove_fn = getattr(storage_mod, "remove_cdz_task", None)
    if not callable(remove_fn):
        await message.answer("⚠️ Функция удаления ЦДЗ пока не подключена.")
        return
 
    try:
        removed = remove_fn(day, idx)
    except TypeError:
        uid = message.from_user.id if message.from_user else 0
        removed = remove_fn(uid, day, idx)
 
    if removed:
        await message.answer(f"🗑 Удалил задание №{idx + 1} за <b>{day}</b>.")
    else:
        await message.answer("Не удалось найти задание с таким номером.")
 
@router.message(F.photo)
async def handle_photo(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else 0
    check_mode = _is_check_mode(user_id)
    instruction = CHECK_INSTRUCTION if check_mode else SOLVE_INSTRUCTION
    caption = (message.caption or "").strip()
 
    thinking = await message.answer(
        "Проверяю решение по фото..." if check_mode else "Разбираю задание по фото..."
    )
    try:
        image_b64 = await _extract_photo_base64(message)
        if not image_b64:
            await thinking.edit_text("⚠️ Не удалось загрузить изображение.")
            return
 
        reply = await ask_gemini(
            user_text=caption,
            image_base64=image_b64,
            system_instruction=instruction,
        )
        await thinking.delete()
        await send_long_message(message, reply)
    except Exception as exc:
        logger.exception("Ошибка при обработке фото: %s", exc)
        await thinking.edit_text("⚠️ Произошла ошибка при обработке фото.")
 
@router.message(F.text)
async def handle_text(message: Message) -> None:
    text = (message.text or "").strip()
    if not text or text.startswith("/"):
        return
 
    user_id = message.from_user.id if message.from_user else 0
    check_mode = _is_check_mode(user_id)
    instruction = CHECK_INSTRUCTION if check_mode else SOLVE_INSTRUCTION
 
    thinking = await message.answer(
        "Проверяю ответ..." if check_mode else "Думаю над заданием..."
    )
    try:
        reply = await ask_gemini(
            user_text=text,
            system_instruction=instruction,
        )
        await thinking.delete()
        await send_long_message(message, reply)
    except Exception as exc:
        logger.exception("Ошибка при обработке текста: %s", exc)
        await thinking.edit_text("⚠️ Произошла ошибка при формировании ответа.")
