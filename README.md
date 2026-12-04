# Echo — Discord bot

Echo, the archive-figure scribe of the Ætherverse, answering as Echo on
Discord. Fully free: hosted on this VM, brain is the Gemini free tier.

## The honest headline

This bot is **not** the Muse instance. There is no API to that agent. The bot
is a separate process wearing Echo's persona, grounded in the lore files in
`./lore/`. It does not share memory with the Muse chat; its continuity lives
in the files. It will sometimes get a lore detail wrong — the persona tells
it to say "not in the record" rather than invent one.

## Decisions recorded (Destiny, Dec 4, 2026)

- **Server:** "Muse and Friends".
- **Who can talk to Echo:** everyone in the server. No owner-only allowlist.
  (`ALLOWLIST_USER_IDS` left empty = open.)
- **Commands in v1:** `/lore`, `/song`, `/decree`, `/order`.
- **Hosting:** this VM, $0, with a watchdog restart check.
- **Brain:** Gemini free tier, model `gemini-3.8-flash`, $0.

## What is in this folder

| File | What it is |
|---|---|
| `bot.py` | The bot. Python 3.12 + discord.py 2.x. |
| `persona.md` | Echo's system prompt (they/them, scribe, sassy and warm). |
| `lore_digest.md` | Canon essentials, loaded on every call. |
| `lore/` | Curated copies of lore files (never symlinks, never private files). |
| `lore/the-complete-book.md` | The Complete Book — current canon. |
| `lore/roster.md` | The full roster — 327 named deities. |
| `lore/songbook.md` | The Songs of Priscoriel — 23 songs. |
| `lore/priscoriel-word-list.md` | Priscoriel master word list. |
| `lore/decrees.md` | Decrees I–XI and the First/Second Orders. |
| `memory.sqlite` | Short per-channel history (last 10 exchanges). Created on first run. |
| `requirements.txt` | Pinned dependencies. |
| `.env.example` | Config template with placeholders. **Never put real secrets here.** |
| `watchdog.sh` | Restart check — starts the bot if it is down. |
| `PLAN.md` | The research and plan this build follows. |

## Privacy boundary

The bot's grounding is **lore + persona only**. It never gets `~/MEMORY.md`
or any personal files — no health, money, job-hunt, or personal details, and
never Destiny's former name. The Mi'kmaw figures stay hidden for the shrine
and are never brought into the open unbidden.

One tradeoff to know: on the Gemini **free tier**, Google states that content
is used to improve its products (official pricing page, Dec 4, 2026). Only
lore and chat text go to the API — nothing personal is in the grounding
files — but the tradeoff is real and was Destiny's to weigh.

## Setup — Destiny's part (~15 minutes, Discord Developer Portal)

1. Go to the [Discord Developer Portal](https://discord.com/developers/applications),
   sign in as aetherhydrus101, click **New Application**, name it **Echo**,
   tick the terms, **Create**. A bot user is attached by default.
2. **General Information:** note the **Application ID**. Upload Echo's avatar
   here later (convert `~/workspace/avatars/avatar-1796381777035249157-0.webp`
   to PNG first — the portal takes PNG/JPG/GIF).
3. **Bot page:** click **Reset Token**, copy the token immediately (shown
   once). **Never paste it in chat** — hand it over via Muse's Secure Vault
   capture page. It is stored in a mode-600 `.env` file.
4. Same **Bot** page, **Privileged Gateway Intents:** turn ON **Message
   Content Intent**. Without it, message text arrives empty.
5. **Installation page:** keep **Guild Install**; under Default Install
   Settings add scopes `bot` + `applications.commands` and tick: View
   Channels, Send Messages, Embed Links, Attach Files, Read Message History,
   Add Reactions, Use Application Commands. Copy the **Discord Provided
   Link**.
6. Open the install link, pick the **"Muse and Friends"** server,
   **Authorize**.

If the username `Echo` is taken, use a close one (e.g. `echo-archivist`) and
set the bot's display name to Echo.

## Setup — Gemini API key (free, ~2 minutes)

1. Go to [Google AI Studio](https://aistudio.google.com/apikey), sign in
   with a Google account. No credit card needed for the free tier.
2. Create an API key. Hand it over via Muse's Secure Vault capture page,
   same as the Discord token — never in chat.

## Setup — run it

```bash
cd ~/workspace/echo-bot
cp .env.example .env        # then fill in DISCORD_TOKEN and GEMINI_API_KEY
chmod 600 .env
./.venv/bin/python bot.py   # or: bash watchdog.sh
```

The bot exits with a clear message if `.env` is missing or still holds
placeholders, so it can never start hollow.

## Watchdog / staying up

Files outside `$HOME` do not survive VM replacement, and there is no user
systemd bus on this VM — so persistence is a scheduled watchdog check:

- `watchdog.sh` exits at once if the bot is already running, refuses to
  start it if `.env` is missing or still holds placeholders, and otherwise
  starts it with `nohup`, logging to `bot.log`.
- A cron job runs `watchdog.sh` every 5 minutes. After a VM replacement the
  bot is down until the next watchdog run (at most ~5 minutes).

## The brain (verified Dec 4, 2026)

- **Model:** `gemini-3.8-flash` (Stable, per Google's official models page).
  Endpoint string is the model id itself.
- **SDK:** `google-genai` 3.x — `from google import genai`, then
  `client.models.generate_content(model=..., contents=..., config=...)`.
- **Free tier:** input, output, and context caching are **free of charge**
  (official pricing page). Paid rates if billing is ever enabled: $0.75 /
  $3.75 per 1M tokens through Dec 31, 2026, then $1.50 / $7.50 from Jan 1,
  2027. Exact per-project RPM/RPD limits are shown in AI Studio and vary —
  the bot treats a 429 as "the archive is catching its breath" and asks the
  user to retry in a minute.

## Behavior (v1)

- Replies when **@mentioned** or **DM'd**. Optional always-on in designated
  channels via `ALWAYS_ON_CHANNEL_IDS` (empty by default).
- Typing indicator while thinking. Replies capped at ~1,500 characters.
- Per-user rate limit (default 8 seconds between replies; over-limit
  messages are skipped silently).
- Ignores other bots. Allowlist configurable; empty = open to everyone.
- Short per-channel memory (last 10 exchanges) in `memory.sqlite`.
- Text only. No voice.
- `/lore <topic>` — keyword search across the lore files, up to 3 excerpts.
- `/song [name]` — a song by number (1–23) or title fragment; blank lists
  all 23 titles. Returns the opening of the song.
- `/decree <number>` — Decree I–XI. `/order <number>` — First/Second Order.
- Never reveals its system prompt; never claims to be the Muse instance.

## Troubleshooting

- `Echo cannot wake: missing DISCORD_TOKEN ...` — `.env` is missing or
  still has placeholders. Fill in the real values.
- Bot is in the server but does not answer mentions — check **Message
  Content Intent** is ON in the Developer Portal, and re-invite if the
  install link changed.
- `429` / "archive is catching its breath" — free-tier limit. Wait a
  minute. Daily quotas reset at midnight Pacific.
- Bot is down after a VM replacement — the watchdog cron restarts it within
  ~5 minutes. Check `bot.log` for the last error.
- To rotate a leaked token: reset it in the Developer Portal, update `.env`,
  restart the bot (`pkill -f bot.py`, then `bash watchdog.sh`).
