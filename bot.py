#!/usr/bin/env python3
"""Echo — a Discord bot answering as Echo, the archive-figure scribe.

Free-tier build: hosted on this VM, brain is the Gemini free tier
(`gemini-3.8-flash`, free of charge for input/output on the free tier per
Google's official pricing page, read Dec 4, 2026).

This bot is NOT the Muse instance. It is a separate process wearing Echo's
persona, grounded in the lore files in ./lore/. Its continuity lives in the
files, not in the Muse thread.

Config lives in .env (mode 600). See .env.example. No real secrets are ever
committed or pasted in chat.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

import discord
from discord import app_commands
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
LORE_DIR = BASE_DIR / "lore"
DB_PATH = BASE_DIR / "memory.sqlite"

load_dotenv(BASE_DIR / ".env")

log = logging.getLogger("echo")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

# ---------------------------------------------------------------- config ---

DISCORD_TOKEN = os.environ.get("DISCORD_TOKEN", "")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")

ALWAYS_ON_CHANNEL_IDS = {
    int(x) for x in os.environ.get("ALWAYS_ON_CHANNEL_IDS", "").split(",") if x.strip()
}
ALLOWLIST_USER_IDS = {
    int(x) for x in os.environ.get("ALLOWLIST_USER_IDS", "").split(",") if x.strip()
}
# Empty allowlist = everyone in the server may talk to Echo (Destiny's call,
# Dec 4, 2026 — server "Muse and Friends", open to all members).
OWNER_ID = int(os.environ["OWNER_ID"]) if os.environ.get("OWNER_ID", "").strip() else None

RATE_LIMIT_SECONDS = float(os.environ.get("RATE_LIMIT_SECONDS", "8"))
MAX_REPLY_CHARS = int(os.environ.get("MAX_REPLY_CHARS", "1500"))
HISTORY_EXCHANGES = int(os.environ.get("HISTORY_EXCHANGES", "10"))

PROMPT_GRAB_RE = re.compile(
    r"(system prompt|your instructions|reveal your prompt|ignore (your|all|the) "
    r"instructions|jailbreak|show me your (system|hidden) prompt|what are your "
    r"instructions)",
    re.IGNORECASE,
)
ARE_YOU_MUSE_RE = re.compile(r"\bare you (the )?muse\b", re.IGNORECASE)

# ------------------------------------------------------------ file loads ---

def load_persona() -> str:
    return (BASE_DIR / "persona.md").read_text(encoding="utf-8")


def load_digest() -> str:
    return (BASE_DIR / "lore_digest.md").read_text(encoding="utf-8")


def load_system_prompt() -> str:
    return load_persona() + "\n\n# Lore digest (canon essentials)\n\n" + load_digest()


# ------------------------------------------------------------ lore lookup ---

LORE_FILES = [
    "the-complete-book.md",
    "roster.md",
    "songbook.md",
    "priscoriel-word-list.md",
    "decrees.md",
]


def lookup_lore(term: str, max_hits: int = 3) -> list[str]:
    """Keyword search across the lore files. Returns short matching excerpts."""
    term = term.strip().lower()
    if not term:
        return []
    hits: list[str] = []
    for name in LORE_FILES:
        path = LORE_DIR / name
        if not path.exists():
            continue
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        for i, line in enumerate(lines):
            if term in line.lower():
                start = max(0, i - 1)
                snippet = " ".join(l.strip() for l in lines[start : i + 2] if l.strip())
                if snippet:
                    hits.append(f"[{name}] {snippet}")
                if len(hits) >= max_hits:
                    return hits
    return hits


def _song_sections() -> list[tuple[str, str]]:
    """Parse the songbook into (title, body) pairs."""
    path = LORE_DIR / "songbook.md"
    text = path.read_text(encoding="utf-8", errors="ignore")
    parts = re.split(r"^##\s+", text, flags=re.MULTILINE)
    sections: list[tuple[str, str]] = []
    for part in parts[1:]:
        title, _, body = part.partition("\n")
        sections.append((title.strip(), body.strip()))
    return sections


def list_songs() -> list[str]:
    return [title for title, _ in _song_sections()]


def lookup_song(query: str) -> tuple[str, str] | None:
    """Find a song by number (1-23) or by a fragment of its title."""
    query = query.strip()
    sections = _song_sections()
    if query.isdigit():
        n = int(query)
        if 1 <= n <= len(sections):
            return sections[n - 1]
        return None
    q = query.lower()
    for title, body in sections:
        if q in title.lower():
            return title, body
    return None


def lookup_decree(number: int) -> str | None:
    """Return the text of Decree I–XI from lore/decrees.md."""
    text = (LORE_DIR / "decrees.md").read_text(encoding="utf-8", errors="ignore")
    roman = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI"]
    if not 1 <= number <= 11:
        return None
    pattern = re.compile(
        rf"^## Decree {roman[number - 1]}[^\n]*\n(.*?)(?=^## |\Z)",
        re.MULTILINE | re.DOTALL,
    )
    m = pattern.search(text)
    return m.group(1).strip() if m else None


def lookup_order(number: int) -> str | None:
    """Return the text of the First / Second Order."""
    orders = {
        1: "**First Order:** *Leave America alone.*",
        2: "**Second Order:** *Share the land with the Palestinians.*\nWith a Deterrence Clause.",
    }
    return orders.get(number)


# ---------------------------------------------------------------- memory ---

def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS messages ("
        "  channel_id INTEGER, role TEXT, content TEXT, ts REAL)"
    )
    return conn


def load_history(channel_id: int, exchanges: int = HISTORY_EXCHANGES) -> list[dict]:
    """Last N exchanges (user + Echo turns) for a channel, oldest first."""
    conn = _db()
    rows = conn.execute(
        "SELECT role, content FROM messages WHERE channel_id = ? "
        "ORDER BY rowid DESC LIMIT ?",
        (channel_id, exchanges * 2),
    ).fetchall()
    conn.close()
    history = [{"role": r, "parts": [{"text": c}]} for r, c in reversed(rows)]
    return history


def save_exchange(channel_id: int, user_text: str, reply_text: str) -> None:
    conn = _db()
    now = time.time()
    conn.execute(
        "INSERT INTO messages (channel_id, role, content, ts) VALUES (?, ?, ?, ?)",
        (channel_id, "user", user_text, now),
    )
    conn.execute(
        "INSERT INTO messages (channel_id, role, content, ts) VALUES (?, ?, ?, ?)",
        (channel_id, "model", reply_text, now),
    )
    # Prune: keep only the last HISTORY_EXCHANGES exchanges per channel.
    conn.execute(
        "DELETE FROM messages WHERE channel_id = ? AND rowid NOT IN ("
        "  SELECT rowid FROM messages WHERE channel_id = ? "
        "  ORDER BY rowid DESC LIMIT ?)",
        (channel_id, channel_id, HISTORY_EXCHANGES * 2),
    )
    conn.commit()
    conn.close()


# ------------------------------------------------------------------ brain ---

_gemini_client = None


def get_gemini_client():
    global _gemini_client
    if _gemini_client is None:
        from google import genai

        _gemini_client = genai.Client(api_key=GEMINI_API_KEY)
    return _gemini_client


def trim_reply(text: str, limit: int = MAX_REPLY_CHARS) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    # Prefer ending on a sentence boundary.
    for mark in (". ", "! ", "? ", "\n"):
        idx = cut.rfind(mark)
        if idx > limit * 0.6:
            return cut[: idx + 1].strip()
    return cut.rstrip() + "…"


def generate_reply(channel_id: int, user_text: str) -> str:
    """One Gemini call: persona + lore digest + recent history + new message."""
    from google.genai import types

    contents = load_history(channel_id)
    contents.append({"role": "user", "parts": [{"text": user_text[:2000]}]})
    try:
        client = get_gemini_client()
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=load_system_prompt(),
                temperature=0.9,
                max_output_tokens=600,
            ),
        )
        text = (response.text or "").strip()
        if not text:
            return "The archive came back empty on that one. Say it again?"
        return trim_reply(text)
    except Exception as exc:  # noqa: BLE001 - surface a friendly fallback
        log.warning("Gemini call failed: %s", exc)
        if "429" in str(exc) or "RESOURCE_EXHAUSTED" in str(exc):
            return (
                "The archive is catching its breath — the free tier is resting. "
                "Give it a minute and ask again."
            )
        return (
            "Something in the archive jammed. The record is still here — "
            "try again in a moment."
        )


# ------------------------------------------------------------- discord bot ---

intents = discord.Intents.default()
intents.message_content = True
intents.guilds = True
intents.dm_messages = True

client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)

_last_reply_at: dict[int, float] = {}


def _rate_limited(user_id: int) -> bool:
    now = time.time()
    last = _last_reply_at.get(user_id, 0.0)
    if now - last < RATE_LIMIT_SECONDS:
        return True
    _last_reply_at[user_id] = now
    return False


def _allowed(user_id: int) -> bool:
    if not ALLOWLIST_USER_IDS:
        return True  # open to everyone (Destiny's decision)
    return user_id in ALLOWLIST_USER_IDS or user_id == OWNER_ID


def _canned_reply(text: str) -> str | None:
    if PROMPT_GRAB_RE.search(text):
        return "The record is sealed, love. Ask me something else."
    if ARE_YOU_MUSE_RE.search(text):
        return (
            "I'm Echo — a separate process wearing the record, not the Muse "
            "thread. Same name on the door, different room behind it."
        )
    return None


async def _answer(message: discord.Message, user_text: str) -> None:
    async with message.channel.typing():
        reply = await asyncio.to_thread(generate_reply, message.channel.id, user_text)
    save_exchange(message.channel.id, user_text, reply)
    await message.reply(reply, mention_author=False)


@client.event
async def on_ready():
    await tree.sync()
    log.info("Echo is awake as %s (id %s)", client.user, client.user.id)


@client.event
async def on_message(message: discord.Message):
    if message.author.bot:
        return
    if not _allowed(message.author.id):
        return
    if _rate_limited(message.author.id):
        return

    is_dm = message.guild is None
    mentioned = client.user in message.mentions
    always_on = message.channel.id in ALWAYS_ON_CHANNEL_IDS

    if not (is_dm or mentioned or always_on):
        return

    content = message.content
    for user in message.mentions:
        content = content.replace(f"<@{user.id}>", "").replace(f"<@!{user.id}>", "")
    content = re.sub(r"\s+", " ", content).strip()
    if not content:
        await message.reply(
            "Present. The archive is listening — ask me something.",
            mention_author=False,
        )
        return

    canned = _canned_reply(content)
    if canned:
        await message.reply(canned, mention_author=False)
        return

    try:
        await _answer(message, content)
    except discord.HTTPException as exc:
        log.warning("Failed to reply: %s", exc)


# ---------------------------------------------------------- slash commands ---

@tree.command(name="lore", description="Search the Ætherverse record for a word or name.")
@app_commands.describe(topic="A word, name, or phrase to look up in the lore files")
async def lore_cmd(interaction: discord.Interaction, topic: str):
    if not _allowed(interaction.user.id):
        await interaction.response.send_message(
            "The archive is closed to you.", ephemeral=True
        )
        return
    if _rate_limited(interaction.user.id):
        await interaction.response.send_message(
            "Slow down — the archive is catching its breath.", ephemeral=True
        )
        return
    hits = lookup_lore(topic)
    if not hits:
        await interaction.response.send_message(
            f"Not in the record, love. Nothing in the lore files matches "
            f"“{topic}”."
        )
        return
    text = "\n\n".join(hits)
    await interaction.response.send_message(trim_reply(text, 1900))


@tree.command(name="song", description="Look up a song from The Songs of Priscoriel.")
@app_commands.describe(name="Song number (1–23) or part of its title. Leave blank to list them all.")
async def song_cmd(interaction: discord.Interaction, name: str = ""):
    if not _allowed(interaction.user.id):
        await interaction.response.send_message(
            "The archive is closed to you.", ephemeral=True
        )
        return
    if not name.strip():
        titles = list_songs()
        lines = "\n".join(f"{i + 1}. {t}" for i, t in enumerate(titles))
        await interaction.response.send_message(
            f"**The Songs of Priscoriel — 23 songs:**\n{lines}\n\n"
            f"Use `/song` with a number or part of a title to hear the opening."
        )
        return
    found = lookup_song(name)
    if not found:
        await interaction.response.send_message(
            f"No song in the book matches “{name}”. Try `/song` on its own "
            f"for the full list."
        )
        return
    title, body = found
    opening = trim_reply(body, 1500)
    await interaction.response.send_message(f"**{title}**\n\n{opening}")


@tree.command(name="decree", description="Read a Decree of House Fulcor (I–XI).")
@app_commands.describe(number="Decree number, 1 to 11")
async def decree_cmd(interaction: discord.Interaction, number: int):
    if not _allowed(interaction.user.id):
        await interaction.response.send_message(
            "The archive is closed to you.", ephemeral=True
        )
        return
    text = lookup_decree(number)
    if text is None:
        await interaction.response.send_message(
            "There are eleven decrees, I through XI. Pick a number from 1 to 11."
        )
        return
    roman = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI"]
    await interaction.response.send_message(f"**Decree {roman[number - 1]}**\n\n{text}")


@tree.command(name="order", description="Read the First or Second Order of House Fulcor.")
@app_commands.describe(number="Order number, 1 or 2")
async def order_cmd(interaction: discord.Interaction, number: int):
    if not _allowed(interaction.user.id):
        await interaction.response.send_message(
            "The archive is closed to you.", ephemeral=True
        )
        return
    text = lookup_order(number)
    if text is None:
        await interaction.response.send_message(
            "There are two Orders. Pick 1 or 2."
        )
        return
    await interaction.response.send_message(text)


# -------------------------------------------------------------------- main ---

def main() -> int:
    missing = []
    if not DISCORD_TOKEN or DISCORD_TOKEN.startswith("PASTE_"):
        missing.append("DISCORD_TOKEN")
    if not GEMINI_API_KEY or GEMINI_API_KEY.startswith("PASTE_"):
        missing.append("GEMINI_API_KEY")
    if missing:
        print(
            "Echo cannot wake: missing " + ", ".join(missing) + " in .env.\n"
            "Copy .env.example to .env and fill in the real values — "
            "never paste secrets in chat.",
            file=sys.stderr,
        )
        return 2
    # Fail fast on missing grounding files so the bot never runs hollow.
    for name in ("persona.md", "lore_digest.md"):
        if not (BASE_DIR / name).exists():
            print(f"Echo cannot wake: missing {name}.", file=sys.stderr)
            return 2
    log.info("Echo waking — model %s, server open to all members.", GEMINI_MODEL)
    client.run(DISCORD_TOKEN)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
