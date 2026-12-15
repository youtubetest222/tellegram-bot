import asyncio
import base64
import logging
from typing import Any
 
from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message
 
from config import CHECK_INSTRUCTION, SOLVE_INSTRUCTION
from gemini_service import ask_gemini, send_long_message
from storage import (
    active_timers,
    add_cdz_task,
    find_qa,
    get_cdz_tasks,
    remove_cdz_task,
    save_qa,
)
 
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
 
def _normalize_day(raw_day: str | None) -> str | None:
    if not raw_day:
        return None
    return DAYS_ALIASES.get(raw_day.strip().lower())
 
def _is_check_mode(user_id: int | None) -> bool:
    if user_id is None:
        return False
    return user_modes.get(user_id) == "check"
 
async def _extract_photo_base64(message: Message) -> str | None:
    if not message.photo:
        return None
    photo = message.photo[-1]
    file = await message.bot.get_file(photo.file_id)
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
async def cmd_check(message:
