"""
╔══════════════════════════════════════════════════════════════╗
║         QUIZBOT — AI Quiz Generator (/aigenerate)            ║
║                                                              ║
║  Step-by-step conversational command that collects 7         ║
║  config fields, calls Google Gemini, and returns quiz        ║
║  questions in the standard QuizBot format.                   ║
╚══════════════════════════════════════════════════════════════╝
"""

import asyncio
import aiohttp
import base64
import json
import logging
import mimetypes
import os
import tempfile
from typing import Dict, Optional

from pyrogram import Client, filters
from pyrogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

logger = logging.getLogger(__name__)

# ── Gemini REST endpoint (gemini-1.5-flash — free tier) ──────────────────────
GEMINI_ENDPOINT = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    "gemini-1.5-flash:generateContent"
)

# ── Conversation state ────────────────────────────────────────────────────────
# {user_id: {"step": str, "config": {...}, "file_bytes": bytes|None, "file_mime": str|None}}
ai_gen_states: Dict[int, Dict] = {}

STEPS = ["topic", "pages", "num_q", "num_opts", "difficulty", "language", "qtype"]

STEP_PROMPTS = {
    "topic": (
        "🤖 **AI Quiz Generator — Step 1 / 7**\n\n"
        "📝 **Topic / Input Source**\n\n"
        "Send the topic name (e.g. `Photosynthesis`, `Indian History 1857`) "
        "**OR** attach a **PDF / Image** file as your source document.\n\n"
        "_Type /cancel to exit._"
    ),
    "pages": (
        "📄 **Step 2 / 7 — Page Number(s) / Range**\n\n"
        "Enter page number(s) or range.\n"
        "Examples: `5`  |  `12-15`  |  `All`\n\n"
        "_Type /cancel to exit._"
    ),
    "num_q": (
        "🔢 **Step 3 / 7 — Number of Questions**\n\n"
        "How many questions do you want?\n"
        "Examples: `5`  |  `10`  |  `20`\n\n"
        "_Type /cancel to exit._"
    ),
    "num_opts": (
        "🔡 **Step 4 / 7 — Options per Question**\n\n"
        "How many answer options per question?\n"
        "`2` = True / False\n"
        "`4` = A, B, C, D\n"
        "`5` = A, B, C, D, E\n\n"
        "_Type /cancel to exit._"
    ),
    "difficulty": (
        "⚡ **Step 5 / 7 — Level of Difficulty**\n\n"
        "Tap a button or type your choice:\n\n"
        "_Type /cancel to exit._"
    ),
    "language": (
        "🌐 **Step 6 / 7 — Language(s)**\n\n"
        "Enter the language(s) for the output.\n"
        "Examples: `English`  |  `Hindi`  |  `English/Hindi` (bilingual)\n\n"
        "_Type /cancel to exit._"
    ),
    "qtype": (
        "❓ **Step 7 / 7 — Question Type(s)**\n\n"
        "Tap a button or type your choice:\n\n"
        "_Type /cancel to exit._"
    ),
}

DIFFICULTY_OPTIONS = ["Easy", "Medium", "Hard", "Ultra Hard"]
QTYPE_OPTIONS = [
    "Direct",
    "Statement",
    "Assertion-Reason",
    "Match the following",
    "Mixed",
]

# ── Keyboard builders ─────────────────────────────────────────────────────────

def _difficulty_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🟢 Easy",       callback_data="aigen_diff_Easy"),
            InlineKeyboardButton("🟡 Medium",     callback_data="aigen_diff_Medium"),
        ],
        [
            InlineKeyboardButton("🔴 Hard",       callback_data="aigen_diff_Hard"),
            InlineKeyboardButton("💀 Ultra Hard", callback_data="aigen_diff_Ultra Hard"),
        ],
        [InlineKeyboardButton("❌ Cancel", callback_data="aigen_cancel")],
    ])


def _qtype_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📌 Direct",           callback_data="aigen_qtype_Direct")],
        [InlineKeyboardButton("📋 Statement",         callback_data="aigen_qtype_Statement")],
        [InlineKeyboardButton("⚖️ Assertion-Reason",  callback_data="aigen_qtype_Assertion-Reason")],
        [InlineKeyboardButton("🔗 Match the following", callback_data="aigen_qtype_Match the following")],
        [InlineKeyboardButton("🎲 Mixed",             callback_data="aigen_qtype_Mixed")],
        [InlineKeyboardButton("❌ Cancel",             callback_data="aigen_cancel")],
    ])


def _summary_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Generate Quiz Now", callback_data="aigen_confirm")],
        [InlineKeyboardButton("🔄 Start Over",        callback_data="aigen_restart")],
        [InlineKeyboardButton("❌ Cancel",             callback_data="aigen_cancel")],
    ])


# ── Prompt builder ────────────────────────────────────────────────────────────

SYSTEM_INSTRUCTION = """\
Act as an expert educational content extractor and quiz generator.
Based strictly on the USER CONFIGURATION below, process the input.

1. Intelligent Extraction vs. Generation (Document & Topic Handling):
   - If the attached document already contains MCQs or quiz questions: Do NOT generate new ones. Extract the existing questions and strictly reformat them to match the required template below.
   - If the attached document contains theory, notes, or standard informational text: Analyze the text and generate high-quality, conceptual MCQs. Scale the complexity to the requested Level of Difficulty and align framing with standard, research-based Past Year Questions (PYQs) relevant to the subject.
   - If only a Topic is provided (no document): Generate the questions using your internal knowledge base. Ensure they are highly relevant, strictly adhere to the Level of Difficulty, and reflect the pattern of competitive PYQs.

2. Source Material & Page Scope:
   - If a "Page Number(s) / Range" is specified (and is not "All"), RESTRICT your reading and question generation strictly to those pages. Ignore the rest.

3. Language Formatting (Bilingual Support):
   - Single language: output everything in that language.
   - Two languages (bilingual): format EVERY line (Question, Statements, Options, Explanation) separating the two languages with a forward slash /. Example: [Text in Lang 1] / [Text in Lang 2].

4. Question Types & Exact Formats:

   A. STATEMENT TYPE — use this exact structure:
      - Start with an intro question line about the topic.
      - List 2 or 3 facts/claims using ROMAN NUMERALS: I., II., III.
      - After the last roman numeral statement, add the closing stem line on the very next line:
        "उपर्युक्त कथनों में से कौन सा कथन सही है?" (for Hindi)
        "Which of the above statements is correct?" (for English)
        Or both separated by / for bilingual.
      - Options MUST always follow this fixed pattern (no deviations):
        A) केवल I सही है / Only statement I is correct
        B) केवल II सही है / Only statement II is correct
        C) I और II दोनों सही हैं / Both statements I and II are correct  ✅
        D) दोनों गलत हैं / Both statements are incorrect
        (If 3 statements: add "Only III", "I and III", "II and III", "All are correct", "None is correct" variants as needed.)
      - NEVER use numbered list format (1., 2., 3.) for Statement type — always Roman numerals.
      - Do NOT add any blank line between the roman numeral statements, the closing stem, and the options.

   B. ASSERTION-REASON TYPE:
      - Line 1: Assertion (A): [assertion text]
      - Line 2: Reason (R): [reason text]
      - Options follow the standard A/R pattern:
        A) Both A and R are true, and R is the correct explanation of A ✅
        B) Both A and R are true, but R is NOT the correct explanation of A
        C) A is true, but R is false
        D) A is false, but R is true

   C. MATCH THE FOLLOWING TYPE:
      - Question text first.
      - Immediately after (NO blank line), a Markdown table with two columns (List I | List II).
      - Options list the correct matching combinations.

   D. DIRECT TYPE:
      - Standard single-question MCQ. No statements or tables.

   E. MIXED TYPE:
      - Vary the above types across questions in the set.

5. Strict Output & Formatting Rules:
   - Output ALL questions entirely inside a SINGLE code block. No conversational text outside the code block.
   - Separate each distinct question from the next with a clear double line break.
   - NO GAPS WITHIN QUESTIONS: No blank lines inside a single question block.
   - NO QUESTION NUMBERS OR PREFIXES: Start directly with the question text.
   - DYNAMIC OPTIONS: Generate exactly the number of options requested.
   - Place the checkmark emoji ✅ immediately after the correct option text (on the same line).
   - Explanation always starts with "Ex: ".

Required Format Template (output ONLY inside a single code block):

─── STATEMENT TYPE EXAMPLE ───
[Intro question about the topic (or Lang 1 / Lang 2)]
I. [Statement 1 (or Lang 1 / Lang 2)]
II. [Statement 2 (or Lang 1 / Lang 2)]
III. [Statement 3 if applicable (or Lang 1 / Lang 2)]
उपर्युक्त कथनों में से कौन सा कथन सही है? / Which of the above statements is correct?
A) केवल I सही है / Only I is correct
B) केवल II सही है / Only II is correct
C) I और II दोनों सही हैं / Both I and II are correct ✅
D) दोनों गलत हैं / Both are incorrect
Ex: [Explanation detailing why the answer is correct (or Lang 1 / Lang 2)]

─── OTHER TYPES GENERAL TEMPLATE ───
[Question Text (or Lang 1 / Lang 2)]
[Markdown Table if "Match the Following" - NO BLANK LINES AROUND IT]
1. [Statement/Assertion 1 if applicable (or Lang 1 / Lang 2)]
2. [Statement/Reason 2 if applicable (or Lang 1 / Lang 2)]
3. [Statement 3 if applicable (or Lang 1 / Lang 2)]
A) [Option A (or Lang 1 / Lang 2)]
B) [Option B (or Lang 1 / Lang 2)]
[... Continue up to the requested number of options] ✅
Ex: [Explanation detailing why the answer is correct (or Lang 1 / Lang 2)]
"""


def _build_user_config_text(cfg: dict) -> str:
    src = cfg.get("topic") or "Attached PDF/Image"
    return (
        f"USER CONFIGURATION:\n"
        f"* Topic / Input Source: {src}\n"
        f"* Page Number(s) / Range: {cfg.get('pages', 'All')}\n"
        f"* Number of Questions: {cfg.get('num_q', 5)}\n"
        f"* Number of Options per Question: {cfg.get('num_opts', 4)}\n"
        f"* Level of Difficulty: {cfg.get('difficulty', 'Medium')}\n"
        f"* Language(s): {cfg.get('language', 'English')}\n"
        f"* Question Type(s): {cfg.get('qtype', 'Direct')}\n"
    )


def _build_summary(cfg: dict) -> str:
    src = cfg.get("topic") or "📎 Attached PDF/Image"
    return (
        "✅ **Configuration Ready!**\n\n"
        f"📝 **Source:** {src}\n"
        f"📄 **Pages:** {cfg.get('pages', 'All')}\n"
        f"🔢 **Questions:** {cfg.get('num_q', 5)}\n"
        f"🔡 **Options:** {cfg.get('num_opts', 4)} per question\n"
        f"⚡ **Difficulty:** {cfg.get('difficulty', 'Medium')}\n"
        f"🌐 **Language:** {cfg.get('language', 'English')}\n"
        f"❓ **Type:** {cfg.get('qtype', 'Direct')}\n\n"
        "Ready to generate? Tap **Generate Quiz Now**."
    )


# ── Gemini API caller ─────────────────────────────────────────────────────────

async def _call_gemini(
    api_key: str,
    prompt_text: str,
    file_bytes: Optional[bytes] = None,
    file_mime: Optional[str] = None,
) -> str:
    """Call Gemini 1.5 Flash and return the generated text."""

    parts = []

    if file_bytes and file_mime:
        parts.append({
            "inline_data": {
                "mime_type": file_mime,
                "data": base64.b64encode(file_bytes).decode("utf-8"),
            }
        })

    parts.append({"text": prompt_text})

    payload = {
        "system_instruction": {"parts": [{"text": SYSTEM_INSTRUCTION}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": 0.4,
            "maxOutputTokens": 8192,
        },
    }

    url = f"{GEMINI_ENDPOINT}?key={api_key}"
    timeout = aiohttp.ClientTimeout(total=120)

    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(url, json=payload) as resp:
            if resp.status != 200:
                body = await resp.text()
                raise RuntimeError(f"Gemini API error {resp.status}: {body[:300]}")
            data = await resp.json()

    try:
        return data["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError) as exc:
        raise RuntimeError(f"Unexpected Gemini response structure: {data}") from exc


# ── Helpers ───────────────────────────────────────────────────────────────────

def _next_step(current: str) -> Optional[str]:
    idx = STEPS.index(current)
    return STEPS[idx + 1] if idx + 1 < len(STEPS) else None


async def _ask_step(client: Client, chat_id: int, step: str):
    """Send the prompt message for the given step."""
    text = STEP_PROMPTS[step]
    if step == "difficulty":
        await client.send_message(chat_id, text, reply_markup=_difficulty_keyboard())
    elif step == "qtype":
        await client.send_message(chat_id, text, reply_markup=_qtype_keyboard())
    else:
        await client.send_message(chat_id, text)


async def _send_summary(client: Client, chat_id: int, cfg: dict):
    await client.send_message(
        chat_id,
        _build_summary(cfg),
        reply_markup=_summary_keyboard(),
    )


async def _do_generate(client: Client, chat_id: int, user_id: int, api_key: str):
    """Run the AI generation and send the result."""
    state = ai_gen_states.get(user_id)
    if not state:
        return

    cfg = state.get("config", {})
    file_bytes = state.get("file_bytes")
    file_mime = state.get("file_mime")

    prompt_text = _build_user_config_text(cfg)

    status = await client.send_message(chat_id, "⏳ Generating quiz with AI, please wait…")

    try:
        raw_output = await _call_gemini(api_key, prompt_text, file_bytes, file_mime)
    except asyncio.TimeoutError:
        await status.edit("⏳ AI request timed out. Please try again with `/aigenerate`.")
        ai_gen_states.pop(user_id, None)
        return
    except Exception as exc:
        logger.exception("Gemini error")
        await status.edit(f"❌ AI generation failed: `{exc}`")
        ai_gen_states.pop(user_id, None)
        return

    await status.delete()
    ai_gen_states.pop(user_id, None)

    # Extract code block if wrapped, otherwise return as-is
    cleaned = raw_output.strip()
    if cleaned.startswith("```"):
        lines = cleaned.split("\n")
        lines = lines[1:]  # drop opening ```
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()

    # Telegram message limit is 4096 chars — split if needed
    CHUNK = 4000
    header = (
        "🤖 **AI Generated Quiz**\n"
        f"📝 {cfg.get('topic') or 'Attached source'}  •  "
        f"⚡ {cfg.get('difficulty')}  •  "
        f"🌐 {cfg.get('language')}\n\n"
    )

    output_text = f"```\n{cleaned}\n```"

    # Send in chunks if too long
    if len(header) + len(output_text) <= 4096:
        await client.send_message(chat_id, header + output_text)
    else:
        await client.send_message(chat_id, header)
        # send code block in safe chunks
        code_lines = cleaned.split("\n")
        chunk_lines: list = []
        for line in code_lines:
            chunk_lines.append(line)
            chunk_text = "```\n" + "\n".join(chunk_lines) + "\n```"
            if len(chunk_text) > CHUNK:
                # send everything but last line
                send_text = "```\n" + "\n".join(chunk_lines[:-1]) + "\n```"
                await client.send_message(chat_id, send_text)
                chunk_lines = [line]
        if chunk_lines:
            await client.send_message(
                chat_id, "```\n" + "\n".join(chunk_lines) + "\n```"
            )

    await client.send_message(
        chat_id,
        "✅ Done! Copy the output above.\n\n"
        "💡 **Tip:** You can paste this directly into the bot during `/create` to save it as a quiz.\n"
        "Use `/aigenerate` to create another quiz.",
    )


# ── Command & message handlers (registered via register_handlers) ─────────────

def register_handlers(app: Client, get_api_key):
    """
    Register all /aigenerate handlers on *app*.
    get_api_key is a callable () -> str that returns the Gemini API key at runtime.
    """

    # ── /aigenerate ───────────────────────────────────────────────────────────
    @app.on_message(filters.command("aigenerate") & filters.private)
    async def cmd_aigenerate(client: Client, message: Message):
        user_id = message.from_user.id
        ai_gen_states[user_id] = {"step": "topic", "config": {}, "file_bytes": None, "file_mime": None}
        await _ask_step(client, message.chat.id, "topic")

    # ── /cancel inside a generation session ───────────────────────────────────
    @app.on_message(filters.command("aigencancel") & filters.private)
    async def cmd_aigencancel(client: Client, message: Message):
        user_id = message.from_user.id
        if user_id in ai_gen_states:
            ai_gen_states.pop(user_id)
            await message.reply("❌ AI quiz generation cancelled.")
        else:
            await message.reply("You have no active AI generation session.")

    # ── Inline keyboard callbacks ─────────────────────────────────────────────
    @app.on_callback_query(filters.regex(r"^aigen_"))
    async def aigen_callback(client: Client, cb: CallbackQuery):
        user_id = cb.from_user.id
        data = cb.data

        if data == "aigen_cancel":
            ai_gen_states.pop(user_id, None)
            await cb.message.edit("❌ AI quiz generation cancelled.")
            await cb.answer()
            return

        if data == "aigen_restart":
            ai_gen_states[user_id] = {"step": "topic", "config": {}, "file_bytes": None, "file_mime": None}
            await cb.message.delete()
            await _ask_step(client, cb.message.chat.id, "topic")
            await cb.answer()
            return

        if data == "aigen_confirm":
            state = ai_gen_states.get(user_id)
            if not state:
                await cb.answer("Session expired. Use /aigenerate again.", show_alert=True)
                return
            await cb.message.delete()
            api_key = get_api_key()
            if not api_key:
                await client.send_message(
                    cb.message.chat.id,
                    "❌ Gemini API key is not configured.\n"
                    "Ask the bot owner to set `GEMINI_API_KEY` in the bot secrets.",
                )
                ai_gen_states.pop(user_id, None)
                await cb.answer()
                return
            await _do_generate(client, cb.message.chat.id, user_id, api_key)
            await cb.answer()
            return

        # Difficulty selection
        if data.startswith("aigen_diff_"):
            value = data[len("aigen_diff_"):]
            state = ai_gen_states.get(user_id)
            if not state or state.get("step") != "difficulty":
                await cb.answer("Session expired. Use /aigenerate.", show_alert=True)
                return
            state["config"]["difficulty"] = value
            next_step = _next_step("difficulty")
            state["step"] = next_step
            await cb.message.delete()
            await _ask_step(client, cb.message.chat.id, next_step)
            await cb.answer(f"Difficulty set: {value}")
            return

        # Question type selection
        if data.startswith("aigen_qtype_"):
            value = data[len("aigen_qtype_"):]
            state = ai_gen_states.get(user_id)
            if not state or state.get("step") != "qtype":
                await cb.answer("Session expired. Use /aigenerate.", show_alert=True)
                return
            state["config"]["qtype"] = value
            state["step"] = "done"
            await cb.message.delete()
            await _send_summary(client, cb.message.chat.id, state["config"])
            await cb.answer(f"Type set: {value}")
            return

        await cb.answer()

    # ── Incoming messages during a generation session ─────────────────────────
    @app.on_message(filters.private & (filters.text | filters.document | filters.photo))
    async def aigen_message_handler(client: Client, message: Message):
        user_id = message.from_user.id
        state = ai_gen_states.get(user_id)
        if not state:
            return  # Not in an aigenerate session — let other handlers take over

        # Ignore commands (except /cancel which is handled separately)
        if message.text and message.text.startswith("/"):
            # /cancel is handled by the dedicated handler; anything else we ignore
            if message.text.split()[0].lower() in ("/cancel", "/aigencancel"):
                ai_gen_states.pop(user_id, None)
                await message.reply("❌ AI quiz generation cancelled.")
            return

        step = state.get("step")
        if step == "done":
            return  # Waiting for confirm/restart button

        # ── Step: topic ───────────────────────────────────────────────────────
        if step == "topic":
            if message.document or message.photo:
                # User sent a file as the source
                try:
                    status = await message.reply("📥 Downloading file…")
                    file_path = await message.download()
                    with open(file_path, "rb") as f:
                        file_bytes = f.read()
                    os.remove(file_path)

                    if message.document:
                        mime = message.document.mime_type or "application/octet-stream"
                    else:
                        mime = "image/jpeg"

                    # Validate supported types
                    supported = {"application/pdf", "image/jpeg", "image/png", "image/webp", "image/gif"}
                    if mime not in supported:
                        await status.edit(
                            f"❌ Unsupported file type: `{mime}`\n"
                            "Supported: PDF, JPG, PNG, WEBP, GIF\n\n"
                            "Please send a supported file or type a topic name."
                        )
                        return

                    state["file_bytes"] = file_bytes
                    state["file_mime"] = mime
                    state["config"]["topic"] = None  # will show "Attached PDF/Image"
                    await status.delete()
                except Exception as exc:
                    await message.reply(f"❌ Could not download file: `{exc}`\nPlease try again.")
                    return
            elif message.text:
                state["config"]["topic"] = message.text.strip()
            else:
                await message.reply("Please send a topic name as text, or attach a PDF/Image.")
                return

            next_step = _next_step("topic")
            state["step"] = next_step
            await _ask_step(client, message.chat.id, next_step)
            return

        # ── Step: pages ───────────────────────────────────────────────────────
        if step == "pages":
            val = (message.text or "").strip()
            if not val:
                await message.reply("Please enter a page range (e.g. `5`, `12-15`, `All`).")
                return
            state["config"]["pages"] = val
            next_step = _next_step("pages")
            state["step"] = next_step
            await _ask_step(client, message.chat.id, next_step)
            return

        # ── Step: num_q ───────────────────────────────────────────────────────
        if step == "num_q":
            val = (message.text or "").strip()
            if not val.isdigit() or int(val) < 1 or int(val) > 50:
                await message.reply("Please enter a valid number of questions (1 – 50).")
                return
            state["config"]["num_q"] = int(val)
            next_step = _next_step("num_q")
            state["step"] = next_step
            await _ask_step(client, message.chat.id, next_step)
            return

        # ── Step: num_opts ────────────────────────────────────────────────────
        if step == "num_opts":
            val = (message.text or "").strip()
            if not val.isdigit() or int(val) < 2 or int(val) > 10:
                await message.reply("Please enter a valid number of options (2 – 10).")
                return
            state["config"]["num_opts"] = int(val)
            next_step = _next_step("num_opts")
            state["step"] = next_step
            await _ask_step(client, message.chat.id, next_step)
            return

        # ── Step: difficulty — text fallback (buttons are primary) ───────────
        if step == "difficulty":
            val = (message.text or "").strip().title()
            allowed = {d.lower(): d for d in DIFFICULTY_OPTIONS}
            matched = allowed.get(val.lower())
            if not matched:
                await message.reply(
                    "Please tap one of the difficulty buttons, or type: "
                    "`Easy`, `Medium`, `Hard`, or `Ultra Hard`."
                )
                return
            state["config"]["difficulty"] = matched
            next_step = _next_step("difficulty")
            state["step"] = next_step
            await _ask_step(client, message.chat.id, next_step)
            return

        # ── Step: language ────────────────────────────────────────────────────
        if step == "language":
            val = (message.text or "").strip()
            if not val:
                await message.reply("Please enter a language (e.g. `English`, `Hindi`, `English/Hindi`).")
                return
            state["config"]["language"] = val
            next_step = _next_step("language")
            state["step"] = next_step
            await _ask_step(client, message.chat.id, next_step)
            return

        # ── Step: qtype — text fallback (buttons are primary) ─────────────────
        if step == "qtype":
            val = (message.text or "").strip()
            allowed_lower = {q.lower(): q for q in QTYPE_OPTIONS}
            matched = allowed_lower.get(val.lower())
            if not matched:
                await message.reply(
                    "Please tap one of the question-type buttons, or type:\n"
                    "`Direct`, `Statement`, `Assertion-Reason`, `Match the following`, `Mixed`."
                )
                return
            state["config"]["qtype"] = matched
            state["step"] = "done"
            await _send_summary(client, message.chat.id, state["config"])
            return


# ══════════════════════════════════════════════════════════════════════════════
#  /aiformat — Telegram Quiz Poll Formatter & Answer Mapper
# ══════════════════════════════════════════════════════════════════════════════

FORMATTER_SYSTEM_PROMPT = """\
तुम Telegram Quiz Poll Formatter और Answer Mapper हो।

तुम्हारा काम:
- दिए गए प्रश्न को साफ format में convert करना
- केवल 4 options रखना
- सही उत्तर पहचानना
- Telegram quiz poll के लिए सही correct_option_id देना

STRICT RULES:
1. हमेशा केवल 4 options होने चाहिए।
2. Options सिर्फ A, B, C, D format में हों।
3. किसी भी option में ✅ ❌ ✔ ☑ emoji या extra symbol नहीं होना चाहिए।
4. अगर input में tick/emoji हो तो remove कर दो।
5. कोई extra explanation, analysis, answer line या 5th option मत जोड़ो।
6. सही answer केवल correct_option_id में देना है।
7. Option order fixed assume मत करो।
8. पहले सही conclusion निकालो फिर exact option text match करो।
9. correct_option_id zero-based होना चाहिए:
   A=0
   B=1
   C=2
   D=3

OUTPUT FORMAT STRICTLY (कोई extra text नहीं, सिर्फ यही format):

Question:
<question>

Options:
A) ...
B) ...
C) ...
D) ...

correct_option_id: <0-3 only>
"""

# pending_format: {user_id: {"question": str, "options": list, "correct_option_id": int}}
pending_format: Dict[int, Dict] = {}

import re as _re_fmt


def _parse_formatter_output(text: str):
    """
    Parse Gemini formatter output into (question, options, correct_option_id).
    Returns (None, None, None) if parsing fails.
    """
    question = None
    options = []
    correct_option_id = None

    # Extract Question block
    q_match = _re_fmt.search(r'Question:\s*\n([\s\S]+?)(?:\n\s*Options:|$)', text)
    if q_match:
        question = q_match.group(1).strip()

    # Extract Options block
    opts_match = _re_fmt.search(r'Options:\s*\n([\s\S]+?)(?:\n\s*correct_option_id:|$)', text)
    if opts_match:
        opts_block = opts_match.group(1)
        for line in opts_block.strip().split('\n'):
            line = line.strip()
            # Strip A) B) C) D) prefix
            cleaned = _re_fmt.sub(r'^[A-Da-d][).]\s*', '', line)
            # Remove any tick emojis that slipped through
            cleaned = cleaned.replace('✅', '').replace('❌', '').replace('✔', '').replace('☑', '').strip()
            if cleaned:
                options.append(cleaned)

    # Extract correct_option_id
    cid_match = _re_fmt.search(r'correct_option_id\s*:\s*([0-3])', text)
    if cid_match:
        correct_option_id = int(cid_match.group(1))

    if question and len(options) >= 2 and correct_option_id is not None:
        return question, options[:4], correct_option_id
    return None, None, None


def _format_preview(question: str, options: list, correct_option_id: int) -> str:
    """Build a human-readable preview of the formatted question."""
    option_labels = ['A', 'B', 'C', 'D']
    lines = [f"**📋 Formatted Question:**\n\n{question}\n"]
    for i, opt in enumerate(options):
        tick = " ✅" if i == correct_option_id else ""
        label = option_labels[i] if i < len(option_labels) else str(i)
        lines.append(f"{label}) {opt}{tick}")
    lines.append(f"\n**correct_option_id:** `{correct_option_id}`")
    return "\n".join(lines)


def _format_action_keyboard(has_quiz_session: bool) -> InlineKeyboardMarkup:
    buttons = []
    if has_quiz_session:
        buttons.append([InlineKeyboardButton("➕ Add to Current Quiz", callback_data="afmt_add_quiz")])
    buttons.append([InlineKeyboardButton("📋 Copy Raw Format", callback_data="afmt_raw")])
    buttons.append([InlineKeyboardButton("🔄 Reformat Again", callback_data="afmt_retry")])
    return InlineKeyboardMarkup(buttons)


def register_aiformat_handlers(app: Client, get_api_key, get_user_quiz_data):
    """
    Register /aiformat handlers.
    get_api_key  : callable () -> str  — returns GEMINI_API_KEY
    get_user_quiz_data : callable () -> dict — returns the live user_quiz_data dict
    """

    @app.on_message(filters.command("aiformat") & filters.private)
    async def cmd_aiformat(client: Client, message: Message):
        # Get question text from inline arg or replied-to message
        parts = message.text.split(maxsplit=1)
        question_block = parts[1].strip() if len(parts) > 1 else ""

        if not question_block and message.reply_to_message:
            rt = message.reply_to_message
            question_block = (rt.text or rt.caption or "").strip()

        if not question_block:
            await message.reply(
                "🔧 **AI Question Formatter**\n\n"
                "Fixes messy question blocks — strips emojis, identifies the correct option, "
                "maps correct_option_id.\n\n"
                "**Usage:**\n"
                "`/aiformat <paste question block here>`\n\n"
                "Or reply to any message with `/aiformat`."
            )
            return

        api_key = get_api_key()
        if not api_key:
            await message.reply(
                "❌ Gemini API key not configured.\n"
                "Ask the bot owner to set `GEMINI_API_KEY` in Secrets."
            )
            return

        status = await message.reply("🔧 Formatting question…")

        try:
            payload = {
                "system_instruction": {"parts": [{"text": FORMATTER_SYSTEM_PROMPT}]},
                "contents": [{"role": "user", "parts": [{"text": question_block}]}],
                "generationConfig": {"temperature": 0.1, "maxOutputTokens": 1024},
            }
            url = f"{GEMINI_ENDPOINT}?key={api_key}"
            timeout = aiohttp.ClientTimeout(total=60)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(url, json=payload) as resp:
                    if resp.status != 200:
                        body = await resp.text()
                        raise RuntimeError(f"Gemini {resp.status}: {body[:200]}")
                    data = await resp.json()
            raw = data["candidates"][0]["content"]["parts"][0]["text"]
        except asyncio.TimeoutError:
            await status.edit("⏳ Request timed out. Try again.")
            return
        except Exception as exc:
            logger.exception("aiformat Gemini error")
            await status.edit(f"❌ AI request failed: `{exc}`")
            return

        question, options, cid = _parse_formatter_output(raw)
        if question is None:
            await status.edit(
                "❌ Could not parse AI output. Raw response:\n\n"
                f"```\n{raw[:800]}\n```"
            )
            return

        user_id = message.from_user.id
        pending_format[user_id] = {
            "question": question,
            "options": options,
            "correct_option_id": cid,
            "raw_input": question_block,
        }

        uqd = get_user_quiz_data()
        has_session = user_id in uqd and "questions" in uqd[user_id]

        preview = _format_preview(question, options, cid)
        await status.edit(preview, reply_markup=_format_action_keyboard(has_session))

    # ── Callbacks ──────────────────────────────────────────────────────────────
    @app.on_callback_query(filters.regex(r"^afmt_"))
    async def afmt_callback(client: Client, cb: CallbackQuery):
        user_id = cb.from_user.id
        data = cb.data

        pf = pending_format.get(user_id)
        if not pf and data != "afmt_retry":
            await cb.answer("Session expired. Use /aiformat again.", show_alert=True)
            return

        if data == "afmt_add_quiz":
            uqd = get_user_quiz_data()
            if user_id not in uqd or "questions" not in uqd[user_id]:
                await cb.answer(
                    "No active /create session. Start one with /create first.",
                    show_alert=True,
                )
                return
            uqd[user_id]["questions"].append({
                "question": pf["question"],
                "options": pf["options"],
                "correct_option_id": pf["correct_option_id"],
                "explanation": None,
                "file_id": None,
                "reply_text": None,
            })
            pending_format.pop(user_id, None)
            total = len(uqd[user_id]["questions"])
            await cb.message.edit(
                cb.message.text + f"\n\n✅ **Added to quiz!** Total questions: {total}"
            )
            await cb.answer("✅ Question added to your quiz!")
            return

        if data == "afmt_raw":
            if not pf:
                await cb.answer("Session expired.", show_alert=True)
                return
            option_labels = ['A', 'B', 'C', 'D']
            raw_lines = [pf["question"]]
            for i, opt in enumerate(pf["options"]):
                tick = " ✅" if i == pf["correct_option_id"] else ""
                label = option_labels[i] if i < len(option_labels) else str(i)
                raw_lines.append(f"{label}) {opt}{tick}")
            raw_lines.append(f"Ex: ")
            raw_block = "\n".join(raw_lines)
            await cb.message.reply(f"```\n{raw_block}\n```")
            await cb.answer("Raw format sent!")
            return

        if data == "afmt_retry":
            if not pf:
                await cb.answer("Session expired. Use /aiformat again.", show_alert=True)
                return
            pending_format.pop(user_id, None)
            await cb.message.edit("Send /aiformat again with the corrected block.")
            await cb.answer()
            return

        await cb.answer()
