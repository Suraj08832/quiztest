# QuizBot — Telegram Quiz Platform

## Overview
A two-process Telegram quiz bot platform built in Python.

- `main.py` — Pyrogram-based main bot (quiz creation, management, analytics, file imports, inline queries, broadcasts, assignments, HTML reports).
- `bot.py` — python-telegram-bot scheduler that runs/dispatches polls, handles concurrent quiz sessions, leaderboards, and result comparisons.
- `c.py`, `func.py` — Helper modules (HTML generation, parsing, utilities).
- `config.py` — Loads all configuration from environment variables (uses `python-dotenv`).

This is a pure backend project — there is no web frontend. The bots talk to Telegram via long polling and persist data to MongoDB.

## Tech Stack
- Python 3.12
- Pyrogram 2.0.106 + TgCrypto (Telegram MTProto client)
- python-telegram-bot 20.7 (Bot API client)
- MongoDB (pymongo + motor)
- PyMySQL (optional web panel sync)
- Pillow, sympy, beautifulsoup4, lxml, pycryptodome, playwright, fpdf2, aiohttp, aiofiles

## Workflows
- **Main Bot** — `python main.py` (console) — Pyrogram quiz creation & management bot
- **Scheduler Bot** — `python bot.py` (console) — PTB quiz scheduler & poll runner

Both run as console workflows; neither listens on an HTTP port.

## Environment Variables / Secrets
Required (must be configured in Replit Secrets):
- `API_ID`, `API_HASH`, `BOT_TOKEN` — Pyrogram main bot credentials
- `BOT_TOKEN_2` — Secondary PTB scheduler bot token
- `MONGO_URI`, `MONGO_URI_2`, `MONGO_URIX` — MongoDB connection strings
- `OWNER_ID` — Space-separated owner Telegram IDs

Optional (enable extra features when set; default to 0/empty):
- `LOG_GROUP` — Log channel chat ID
- `FORCE_SUB` — Force-subscribe channel ID
- `BOT_GROUP` — Community group ID
- `CHANNEL_ID` — Announcement channel ID
- `MASTER_KEY`, `IV_KEY` — AES key + IV for quiz file encryption (needed for encrypted quiz import/export)
- `DB_NAME` (default `quiz_bot`)
- `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, `MYSQL_PASS`, `MYSQL_DB` — Optional MySQL panel sync
- `FREEMIUM_LIMIT`, `PREMIUM_LIMIT` — Quiz limits
- `PAY_API`, `YT_COOKIES`, `INSTA_COOKIES`, `UMODE`, `FREE_BOT`

## Setup Notes
- All Python dependencies from `requirements.txt` are installed in `.pythonlibs/`.
- To start the bots, run the **Main Bot** and **Scheduler Bot** workflows from the Replit interface.
- Secrets must be set before starting either workflow or the bots will fail to authenticate.

## Recent Changes
- 2026-04-26: Initial Replit import. Installed Python dependencies pinned in `requirements.txt`. Configured two console workflows (`Main Bot`, `Scheduler Bot`). Verified both bots authenticate with Telegram and connect to MongoDB.
- 2026-05-16: Fresh clone setup. Reinstalled all dependencies. Reconfigured `Main Bot` and `Scheduler Bot` console workflows.
