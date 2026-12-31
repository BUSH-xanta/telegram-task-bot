# Telegram Task Bot

[Русский](README.md) | **English**

A single-group task tracker for Telegram built with Python 3.12, aiogram 3, PostgreSQL, and Redis. Create tasks in your work chat, assign teammates, track deadlines, and receive two shared digests per day.

## What it looks like

The illustrations below are **demo mockups with fictional tasks and users**, generated from the actual message renderers and button labels. They are not screenshots of a real conversation and do not require a connection to Telegram. The sample messages are in Russian, matching the bot's current interface.

| Task card | Morning digest (09:00 Moscow time) |
| --- | --- |
| ![Demo task card mockup](docs/previews/task-card.svg) | ![Demo morning digest mockup](docs/previews/daily-summary.svg) |

- 📝 `/task` — guided task creation: title, description, priority, assignees, deadline, and recurrence.
- 📋 `/tasks` — active tasks with filters and sorting; `/mytasks` — tasks assigned to you.
- ✅ Task cards update after actions (start, complete, reschedule, cancel, and more).
- 🔁 Recurring tasks, an archive of completed/cancelled tasks, and a change history.
- ⏰ Shared digests at 09:00 and 20:00 Moscow time: overdue tasks, tasks due today, and tasks due tomorrow. Individual automatic reminders in the group or private messages are disabled.

## Getting started with Docker Compose

### 1. Prepare your environment

Install Git and Docker with Compose v2 (Docker Desktop for Windows/macOS or Docker Engine and the Compose plugin for Linux). Verify the installation and clone the repository:

```bash
git --version
docker --version
docker compose version
git clone https://github.com/BUSH-xanta/telegram-task-bot.git
cd telegram-task-bot
```

Create a test bot through the official `@BotFather` (`/newbot`). Keep the token private. Use a separate group that you manage for your first run.

- Add the bot as an administrator of that group. Grant it the “Delete messages” permission so it can clean up intermediate wizard messages.
- If the bot needs to receive ordinary group messages and mentions by `@username`, disable its privacy mode through `@BotFather` (`/setprivacy`).
- Find the numeric ID of your Telegram account (`BOT_OWNER_ID`) and the group's numeric ID (`ALLOWED_CHAT_ID`, typically a negative ID like `-100…`), for example through your group administrators or the official Bot API. A username cannot replace a numeric ID.
- For a group with topics, also identify the numeric ID of the intended topic (`ALLOWED_MESSAGE_THREAD_ID`) if you want task cards and digests delivered there. Ordinary groups do not require this setting.

### 2. Create your local configuration file

Linux/macOS (Bash):

```bash
cp .env.example .env
```

Windows (PowerShell):

```powershell
Copy-Item .env.example .env
notepad .env
```

Open `.env` in a text editor and fill in the values from the example:

| Setting | What to provide |
| --- | --- |
| `BOT_TOKEN` | Token of the bot you created |
| `BOT_OWNER_ID` | Numeric account ID of the owner (internal administrator) |
| `ALLOWED_CHAT_ID` | Numeric ID of the working group |
| `ALLOWED_MESSAGE_THREAD_ID` | Optional: ID of the working topic in a forum group |
| `POSTGRES_DB`, `POSTGRES_USER` | Keep `taskbot` or change consistently with `DATABASE_URL` |
| `POSTGRES_PASSWORD` | Unique password. Use URL-safe characters or percent-encode them in the URL |
| `DATABASE_URL` | PostgreSQL URL with the same database, user, and password; the Compose hostname is `postgres` |
| `REDIS_URL` | Keep `redis://redis:6379/0` for local Compose |
| `TIMEZONE` | `Europe/Moscow` (required business timezone) |
| `BACKUP_RETENTION_DAYS` | Defaults to 14 |

**Do not publish your `.env`, tokens, passwords, or backups in Git/GitHub.** Do not use the example placeholder values for a real deployment.

### 3. Start the containers

```bash
docker compose config --quiet
docker compose up -d --build
docker compose ps -a
docker compose logs --tail=80 migrate bot worker
```

The `migrate` service runs `alembic upgrade head` and should finish successfully. The `bot`, `worker`, `postgres`, and `redis` containers should be running; `backup` waits for the scheduled backup time.

If your group has topics, provide `ALLOWED_MESSAGE_THREAD_ID` in `.env`. Without it, standalone group messages are sent to General. Private messages are unaffected.

### 4. Try the first task in your test group

1. Participants with Telegram usernames send a message in the test group to register; they can open the bot privately and send `/start` when needed.
2. Run `/task Demo task`, choose a priority, and select a registered assignee.
3. Enter today's date or a future date using DD.MM.YYYY. The deadline is set to 23:59:59 Moscow time (the card displays 23:59).
4. Confirm the task. Open it using `/tasks`, choose “Перенести” (reschedule), and enter a new date. Confirm that the card updates. Complete the task and check `/archive`.
5. To check the shared digest, leave test tasks open with deadlines today and tomorrow. At 09:00/20:00 Moscow time, the worker should send the digest to the configured group or topic. Automatic individual reminders are disabled.

When a task is created or cancelled, the wizard removes its intermediate messages and the author's responses to its prompts. The final card is kept. If the bot cannot delete other participants' messages, task creation still succeeds, but cleanup may be incomplete. The wizard message IDs are stored in Redis; ordinary group messages are not collected in that list.

### 5. Maintenance

```bash
docker compose logs -f bot worker
docker compose stop
docker compose start
```

The `bot`, `worker`, `postgres`, `redis`, and `backup` containers use `restart: unless-stopped`; `migrate` runs once before them. PostgreSQL and Redis persistent data is stored in Docker volumes.

- Do not delete the volumes during a routine restart.
- Backups are stored in `./backups`; include this directory in your VPS backup plan. The backup service creates a daily dump at 03:00 `Europe/Moscow` and keeps the latest 14 files (configurable).
- If a migration fails, first inspect `docker compose logs --tail=100 migrate` and verify the database settings.
- If the bot does not start, verify the group ID and administrator permissions. Use only one polling instance per token; do not launch another instance on a different server at the same time.

## Tests and development

Python 3.12 is required. Tests use fictional data, mocked Telegram calls/repositories, and do not need a running bot, PostgreSQL, or Redis. Do not create a `.env` file for unit tests.

Linux/macOS:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
```

Windows (PowerShell):

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Then run:

```bash
python -m pip install -c requirements-ci.txt -e ".[dev]"
python -m pip check
ruff check app tests alembic scripts/generate_previews.py
python -m compileall -q app alembic scripts/generate_previews.py
python -m pytest -q
python -m scripts.generate_previews --check
```

`requirements-ci.txt` constrains runtime/development dependencies to versions tested on Python 3.12 on Linux (without hashes). CI uses these constraints, runs syntax checks, lint, unit tests, and checks whether the demo mockups are up to date on pushes and pull requests. It also validates the Compose configuration with placeholder settings. PostgreSQL integration testing and testing against the real Telegram service can be performed separately in a dedicated test environment.

To regenerate the illustrations after changing the renderers:

```bash
python -m scripts.generate_previews
```

## Architecture

- `app/bot`: commands, conversation state (FSM), buttons, and task cards; no SQL queries here.
- `app/services`: permissions, task transitions, participant validation, and recurrence.
- `app/db/repositories`: SQL model access; Protocol contracts are defined in `interfaces.py`.
- `app/scheduler`: a worker manages durable scheduling, delivery, and retries.
- `app/domain`: shared enums, Pydantic DTOs, exceptions, and ports for the Telegram API.

All transactions are opened at the service/worker level through `AsyncSession`. When task transitions happen concurrently, the service locks the `Task` row with `SELECT ... FOR UPDATE`; recurring operations lock the `RecurrenceSeries` row. The unique index on `(recurrence_series_id, scheduled_due_at)` additionally prevents two tasks from being created for the same recurrence period. Changes to a recurring task update the current task and the series template in one transaction. `scheduled_due_at` retains the period's original date; `due_at` may change when an individual occurrence is rescheduled.

`ScheduledNotification` stores a logical event, while `NotificationDelivery` represents individual group or private-message delivery records. The unique `deduplication_key` prevents duplicate scheduling; `claimed_until`, `status`, `attempt_count`, and `next_attempt_at` support worker concurrency and retries. Exactly-once delivery after a Telegram network error cannot be guaranteed without idempotency in the Bot API; the worker uses persisted state and leases to minimize duplicates.

All datetimes are timezone-aware. Business dates are calculated in `Europe/Moscow`; a deadline represents 23:59:59 on the specified day. PostgreSQL is the persistent source of truth; Redis stores only FSM state and short-lived locks.

The bot uses long polling only; stop it before switching to a webhook.
