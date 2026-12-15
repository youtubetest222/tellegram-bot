import asyncio
from datetime import date, timedelta
import json
import os
import re
 
ANSWERS_DB_FILE = "answers_db.json"
 
active_timers: dict[int, asyncio.Task] = {}
check_mode_users: set[int] = set()
awaiting_token_users: set[int] = set()
logged_in_users: set[int] = set()
user_screen: dict[int, str] = {}
user_week_offset: dict[int, int] = {}
# {user_id: {week_offset: {day_idx: [task_str, ...]}}}
user_schedule: dict[int, dict[int, dict[int, list[str]]]] = {}
 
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
 
def normalize_text(s: str) -> str:
    s = s.lower().strip()
    s = re.sub(r"[^\w\sа-яёa-z0-9]", " ", s, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", s).strip()
 
def load_answers_db() -> list[dict]:
    if not os.path.exists(ANSWERS_DB_FILE):
        return []
    try:
        with open(ANSWERS_DB_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:
        return []
 
def save_answers_db(entries: list[dict]) -> None:
    with open(ANSWERS_DB_FILE, "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, indent=2)
 
answers_db: list[dict] = load_answers_db()
 
def search_in_answers_db(query: str) -> dict | None:
    q_norm = normalize_text(query)
    if len(q_norm) < 4:
        return None
    q_words = set(q_norm.split())
    best_match = None
    best_score = 0.0
 
    for item in answers_db:
        stored_q = normalize_text(item.get("question", ""))
        if not stored_q:
            continue
        if q_norm == stored_q or q_norm in stored_q or stored_q in q_norm:
            return item
        s_words = set(stored_q.split())
        if q_words and s_words:
            overlap = len(q_words & s_words) / max(len(q_words), len(s_words))
            if overlap >= 0.75 and overlap > best_score:
                best_score = overlap
                best_match = item
 
    return best_match
