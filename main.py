import asyncio
import json
import logging
import os
 
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import Update
from aiohttp import web
 
from config import BASE_URL, SECRET, TOKEN
from gemini_service import close_http_session, get_http_session
from handlers import router
from storage import active_timers
 
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("main")
 
bot = Bot(
    token=TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML),
)
dp = Dispatcher()
dp.include_router(router)
 
async def health(request: web.Request) -> web.Response:
    return web.Response(text="Bot is running!")
 
async def webhook(request: web.Request) -> web.Response:
    if request.headers.get("X-Telegram-Bot-Api-Secret-Token") != SECRET:
        logger.warning("Отклонён запрос к /webhook: неверный секретный токен")
        raise web.HTTPUnauthorized(text="Invalid secret token")
 
    try:
        data = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        logger.warning("Получен некорректный JSON в теле /webhook")
        raise web.HTTPBadRequest(text="Invalid JSON payload")
 
    update = Update.model_validate(data, context={"bot": bot})
    await dp.feed_update(bot, update, bot=bot)
    return web.Response(text="OK")
 
async def startup(app: web.Application) -> None:
    await get_http_session()
    webhook_url = f"{BASE_URL.rstrip('/')}/webhook"
    await bot.set_webhook(
        url=webhook_url,
        secret_token=SECRET,
        drop_pending_updates=False,
    )
    logger.info("Вебхук установлен на %s", webhook_url)
 
async def cleanup(app: web.Application) -> None:
    logger.info("Остановка бота и освобождение ресурсов...")
    running_tasks = [
        task for task in active_timers.values() if task is not None and not task.done()
    ]
    for task in running_tasks:
        task.cancel()
    if running_tasks:
        await asyncio.gather(*running_tasks, return_exceptions=True)
    active_timers.clear()
 
    await close_http_session()
    await bot.session.close()
    logger.info("Ресурсы успешно закрыты")
 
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
