from aiogram.types import KeyboardButton, ReplyKeyboardMarkup
 
from config import DAY_NAMES
 
main_menu = ReplyKeyboardMarkup(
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
 
def build_schedule_keyboard(span: str, day_counts: list[int]) -> ReplyKeyboardMarkup:
    day_rows = [
        [KeyboardButton(text=f"{day_name} ({day_counts[idx]})")]
        for idx, day_name in enumerate(DAY_NAMES)
    ]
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
