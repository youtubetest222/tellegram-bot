import os
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton, Update
 
TOKEN = os.environ["BOT_TOKEN"]
SECRET = os.environ["WEBHOOK_SECRET"]
BASE_URL = os.environ["RENDER_EXTERNAL_URL"]
 
bot = Bot(token=TOKEN)
dp = Dispatcher()
 
menu = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="ℹ️ О боте")],
        [KeyboardButton(text="🆘 Помощь")],
        [KeyboardButton(text="🚀 Начать")]
    ],
    resize_keyboard=True
)
 
@dp.message(CommandStart())
async def start(message: Message):
    await message.answer(
        "👋 Привет! Добро пожаловать!\n\nВыбери действие:",
        reply_markup=menu
    )
 
@dp.message(Command("help"))
async def help_command(message: Message):
    await message.answer(
        "/start — главное меню\n/help — помощь",
        reply_markup=menu
    )
 
@dp.message(F.text == "ℹ️ О боте")
async def about(message: Message):
    await message.answer("🤖 Я твой Telegram-бот!")
 
@dp.message(F.text == "🆘 Помощь")
async def help_button(message: Message):
    await help_command(message)
 
@dp.message(F.text == "🚀 Начать")
async def begin(message: Message):
    await message.answer("🚀 Отлично! Начинаем!")
 
@dp.message()
async def other(message: Message):
    await message.answer("Нажми кнопку меню или введи /help.")
 
async def health(request):
    return web.Response(text="Bot is running!")
 
async def webhook(request):
    if request.headers.get(
        "X-Telegram-Bot-Api-Secret-Token"
    ) != SECRET:
        raise web.HTTPUnauthorized()
 
    data = await request.json()
    update = Update.model_validate(data, context={"bot": bot})
    await dp.feed_update(bot, update)
    return web.Response(text="OK")
 
async def startup(app):
    await bot.set_webhook(
        f"{BASE_URL.rstrip('/')}/webhook",
        secret_token=SECRET
    )
 
async def cleanup(app):
    await bot.session.close()
 
app = web.Application()
app.router.add_get("/", health)
app.router.add_post("/webhook", webhook)
app.on_startup.append(startup)
app.on_cleanup.append(cleanup)
 
if __name__ == "__main__":
    web.run_app(app, host="0.0.0.0",
                port=int(os.environ.get("PORT", 10000)))
