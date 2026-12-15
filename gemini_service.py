from aiogram.types import Message
import aiohttp
 
from config import CHECK_INSTRUCTION, GEMINI_API_KEY, GEMINI_MODEL, SOLVE_INSTRUCTION
 
_shared_session: aiohttp.ClientSession | None = None
 
async def get_http_session() -> aiohttp.ClientSession:
    global _shared_session
    if _shared_session is None or _shared_session.closed:
        timeout = aiohttp.ClientTimeout(total=60)
        _shared_session = aiohttp.ClientSession(timeout=timeout)
    return _shared_session
 
async def close_http_session() -> None:
    global _shared_session
    if _shared_session is not None and not _shared_session.closed:
        await _shared_session.close()
    _shared_session = None
 
def _extract_response_text(data: dict) -> str:
    prompt_feedback = data.get("promptFeedback") or {}
    if prompt_feedback.get("blockReason"):
        return f"⚠️ Запрос заблокирован фильтром безопасности ({prompt_feedback['blockReason']}). Попробуй переформулировать условие."
 
    candidates = data.get("candidates") or []
    if not candidates:
        return "⚠️ Модель не вернула вариантов ответа. Попробуй отправить запрос ещё раз."
 
    first = candidates[0]
    finish_reason = first.get("finishReason")
    content = first.get("content") or {}
    parts = content.get("parts") or []
 
    texts = [
        part["text"]
        for part in parts
        if isinstance(part, dict) and isinstance(part.get("text"), str) and part["text"].strip()
    ]
 
    if texts:
        result = "\n".join(texts).strip()
        if finish_reason == "MAX_TOKENS":
            result += "\n\n<i>⚠️ Ответ был обрезан по лимиту длины.</i>"
        return result
 
    if finish_reason:
        return f"⚠️ Ответ не сформирован (причина завершения: {finish_reason})."
 
    return "⚠️ Не удалось прочитать ответ модели."
 
async def ask_gemini(
    user_text: str,
    image_base64: str | None = None,
    system_instruction: str = SOLVE_INSTRUCTION,
    session: aiohttp.ClientSession | None = None,
) -> str:
    if not GEMINI_API_KEY:
        return (
            "⚠️ Не задан ключ <code>GEMINI_API_KEY</code> в переменных окружения Render.\n"
            "Добавь его в разделе <b>Environment</b> и перезапусти сервис."
        )
 
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{GEMINI_MODEL}:generateContent"
    )
 
    headers = {
        "x-goog-api-key": GEMINI_API_KEY,
        "Content-Type": "application/json",
    }
 
    parts: list[dict] = []
    if image_base64:
        parts.append(
            {
                "inline_data": {
                    "mime_type": "image/jpeg",
                    "data": image_base64,
                }
            }
        )
 
    prompt_text = (user_text or "").strip()
    if not prompt_text:
        prompt_text = (
            "Проверь мой ответ на изображении и объясни решение."
            if system_instruction == CHECK_INSTRUCTION
            else "Разбери задание с изображения по шагам в школьном оформлении."
        )
    parts.append({"text": prompt_text})
 
    payload = {
        "system_instruction": {"parts": [{"text": system_instruction}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {"temperature": 0.2},
    }
 
    client = session or await get_http_session()
 
    try:
        async with client.post(url, headers=headers, json=payload) as resp:
            if resp.status != 200:
                err_text = (await resp.text()).strip()
                return f"❌ Ошибка Gemini API ({resp.status}): {err_text[:300]}"
            data = await resp.json()
    except aiohttp.ClientError as exc:
        return f"❌ Сетевая ошибка при обращении к Gemini API: {exc}"
    except Exception as exc:
        return f"⚠️ Непредвиденная ошибка при запросе к Gemini: {exc}"
 
    return _extract_response_text(data)
 
def _split_text(text: str, limit: int = 3800) -> list[str]:
    if len(text) <= limit:
        return [text]
 
    chunks: list[str] = []
    current = ""
 
    for line in text.splitlines(keepends=True):
        if len(line) > limit:
            if current:
                chunks.append(current)
                current = ""
            for i in range(0, len(line), limit):
                chunks.append(line[i : i + limit])
            continue
 
        if len(current) + len(line) > limit:
            chunks.append(current)
            current = line
        else:
            current += line
 
    if current:
        chunks.append(current)
 
    return chunks
 
async def send_long_message(message: Message, text: str, parse_mode: str | None = None) -> None:
    for part in _split_text(text):
        await message.answer(part, parse_mode=parse_mode)
 
def get_instruction(is_check: bool) -> str:
    return CHECK_INSTRUCTION if is_check else SOLVE_INSTRUCTION
