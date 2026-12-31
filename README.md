# Telegram Task Bot

**English** | [Русский](#русский) | [English README](README.en.md)

## English

A single-group task tracker for Telegram built with Python 3.12, aiogram 3, PostgreSQL, and Redis. Create tasks in your work chat, assign teammates, track deadlines, and receive two shared digests per day.

## Features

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

`requirements-ci.txt` constrains runtime/development dependencies to versions tested on Python 3.12 on Linux (without hashes). CI uses these constraints, runs syntax checks, lint, unit tests, and checks message rendering on pushes and pull requests. It also validates the Compose configuration with placeholder settings. PostgreSQL integration testing and testing against the real Telegram service can be performed separately in a dedicated test environment.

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

---

## Русский

Одногрупповой таск-трекер для Telegram на Python 3.12, aiogram 3, PostgreSQL и Redis. Создавайте задачи в рабочей беседе, назначайте исполнителей, отслеживайте сроки и получайте две общие сводки в день.

## Возможности

- 📝 `/task` — мастер создания задачи: название, описание, приоритет, исполнители, дедлайн и повторение.
- 📋 `/tasks` — активные задачи с фильтрами и сортировкой; `/mytasks` — свои задачи.
- ✅ Карточки обновляются после действий (начать, выполнить, перенести, отменить и др.).
- 🔁 Повторяющиеся задачи; архив выполненных/отменённых задач и история изменений.
- ⏰ Общие сводки в 09:00 и 20:00 МСК: просроченные задачи, дедлайн сегодня, дедлайн завтра. Отдельных автоматических напоминаний в группе или личных сообщениях нет.

## Запуск с Docker Compose

### 1. Подготовьте окружение

Установите Git и Docker с Compose v2 (Docker Desktop для Windows/macOS или Docker Engine и Compose plugin для Linux). Проверьте:

```bash
git --version
docker --version
docker compose version
git clone https://github.com/BUSH-xanta/telegram-task-bot.git
cd telegram-task-bot
```

Создайте тестового бота через официальный `@BotFather` (`/newbot`). Полученный токен храните у себя. Для первого запуска используйте отдельную группу, которой вы управляете.

- Добавьте бота администратором этой группы. Дайте право «Удаление сообщений» для очистки промежуточных сообщений мастера.
- При необходимости получения обычных сообщений и обращений по `@username` отключите privacy mode у этого бота через `@BotFather` (`/setprivacy`).
- Узнайте числовой ID своего аккаунта (`BOT_OWNER_ID`) и группы (`ALLOWED_CHAT_ID`, обычно отрицательный ID вида `-100…`), например из вашей администрации группы или официального Bot API. Имя пользователя вместо числового ID не подойдёт.
- Для группы с темами также определите числовой ID выбранной темы (`ALLOWED_MESSAGE_THREAD_ID`), если хотите отправлять туда карточки и сводки. Для обычной группы эта настройка не нужна.

### 2. Создайте локальный файл настроек

Linux/macOS (Bash):

```bash
cp .env.example .env
```

Windows (PowerShell):

```powershell
Copy-Item .env.example .env
notepad .env
```

Откройте `.env` в текстовом редакторе и заполните параметры из примера:

| Параметр | Что указать |
| --- | --- |
| `BOT_TOKEN` | Токен созданного вами бота |
| `BOT_OWNER_ID` | Числовой ID владельца (внутреннего администратора) |
| `ALLOWED_CHAT_ID` | Числовой ID рабочей группы |
| `ALLOWED_MESSAGE_THREAD_ID` | Необязательно: ID рабочей темы, если в группе есть темы |
| `POSTGRES_DB`, `POSTGRES_USER` | Оставьте `taskbot` или измените согласованно с `DATABASE_URL` |
| `POSTGRES_PASSWORD` | Уникальный пароль. Указывайте символы, допустимые в URL, либо экранируйте их в URL |
| `DATABASE_URL` | PostgreSQL URL с теми же БД, пользователем и паролем; хост в Compose — `postgres` |
| `REDIS_URL` | Оставьте `redis://redis:6379/0` для локального Compose |
| `TIMEZONE` | `Europe/Moscow` (обязательная бизнес-зона) |
| `BACKUP_RETENTION_DAYS` | По умолчанию 14 |

**Не публикуйте `.env`, токены, пароли или резервные копии в Git/GitHub.** Не используйте значения-заглушки из примера при реальном запуске.

### 3. Запустите контейнеры

```bash
docker compose config --quiet
docker compose up -d --build
docker compose ps -a
docker compose logs --tail=80 migrate bot worker
```

Сервис `migrate` выполнит `alembic upgrade head` и должен завершиться успешно. Контейнеры `bot`, `worker`, `postgres` и `redis` должны работать; `backup` ожидает время резервного копирования.

Если в группе включены темы, задайте `ALLOWED_MESSAGE_THREAD_ID` в `.env`. Без этой настройки самостоятельные сообщения Telegram отправляет в General. Личные сообщения настройка не затрагивает.

### 4. Первый тест в своей тестовой группе

1. Участники с Telegram username отправляют сообщение в тестовой группе для регистрации; при необходимости открывают бота в ЛС и используют `/start`.
2. Выполните `/task Демо-задача`, выберите приоритет и назначьте зарегистрированного исполнителя.
3. Введите текущую или будущую дату строго в формате ДД.ММ.ГГГГ. Проверьте, что дедлайн — 23:59:59 МСК (в карточке показывается 23:59).
4. Подтвердите создание. Откройте задачу через `/tasks`, нажмите «Перенести», задайте новую дату и проверьте изменение карточки. Завершите задачу и проверьте `/archive`.
5. Для проверки общей сводки оставьте открытые тестовые задачи с дедлайнами на сегодня и завтра; в 09:00/20:00 МСК worker должен отправить их в настроенную группу или тему. Автоматические индивидуальные напоминания отключены.

После создания или отмены задачи мастер удаляет свои промежуточные сообщения и ответы автора на его шаги. Итоговая карточка сохраняется. Если у бота нет права удаления чужих сообщений, задача создаётся, но очистка может быть неполной. Список ID сообщений мастера хранится в Redis; обычные сообщения группы в этот список не попадают.

### 5. Обслуживание

```bash
docker compose logs -f bot worker
docker compose stop
docker compose start
```

Контейнеры `bot`, `worker`, `postgres`, `redis`, `backup` используют `restart: unless-stopped`; `migrate` запускается один раз перед ними. Постоянные данные PostgreSQL и Redis лежат в Docker volumes.

- Не удаляйте volumes при обычном перезапуске.
- Бэкапы сохраняются в `./backups`; каталог нужно включить в резервное копирование VPS. Сервис backup создаёт dump ежедневно в 03:00 `Europe/Moscow` и хранит 14 последних файлов (настраивается).
- Если миграция завершилась с ошибкой, сначала изучите `docker compose logs --tail=100 migrate` и проверьте настройки БД.
- Если бот не запускается, проверьте числовой ID группы и права администратора. Используйте один экземпляр polling для одного токена; не запускайте параллельно на другом сервере.

## Проверки и разработка

Требуется Python 3.12. Тесты работают на фиктивных данных, с подменами Telegram/репозиториев и без запущенного бота, PostgreSQL или Redis. Не создавайте `.env` для unit-тестов.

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

Затем:

```bash
python -m pip install -c requirements-ci.txt -e ".[dev]"
python -m pip check
ruff check app tests alembic scripts/generate_previews.py
python -m compileall -q app alembic scripts/generate_previews.py
python -m pytest -q
python -m scripts.generate_previews --check
```

`requirements-ci.txt` фиксирует версии runtime/dev зависимостей, проверенные в Python 3.12 на Linux (без хэшей). CI использует эти ограничения, проверяет синтаксис, линтер, unit-тесты и контроль рендеринга карточек при push и pull request, а также валидирует Compose-конфигурацию с фиктивными настройками. Интеграционное тестирование с PostgreSQL и реальный Telegram можно проводить отдельно только в тестовом окружении.

## Границы слоёв

- `app/bot`: команды, FSM, кнопки и отображение карточек; SQL запросов здесь нет.
- `app/services`: проверка прав, переходы задачи, проверка участников и повторения.
- `app/db/repositories`: SQL доступ к моделям; Protocol контракты описаны в `interfaces.py`.
- `app/scheduler`: постоянное расписание, доставку и повторные попытки обеспечивает worker.
- `app/domain`: общие enum, Pydantic DTO, ошибки и порты для Telegram API.

Все транзакции открываются на уровне service/worker через `AsyncSession`. Для конкурентного перехода задачи service блокирует строку `Task` через `SELECT ... FOR UPDATE`; для серии повторения — строку `RecurrenceSeries`. Уникальный индекс `(recurrence_series_id, scheduled_due_at)` дополнительно предотвращает создание двух задач на один период. При изменении повторяющейся задачи service обновляет текущую задачу и шаблон серии в одной транзакции. `scheduled_due_at` сохраняет дату периода; `due_at` может меняться при переносе конкретного экземпляра.

Повторная отправка уже установленного дедлайна ничего не меняет: дубликат события в истории не создаётся, расписание уведомлений не пересобирается. Сравнение учитывает timezone-aware моменты времени, поэтому значения одного дедлайна в разных часовых поясах считаются одинаковыми.

`ScheduledNotification` хранит логическое событие, а `NotificationDelivery` — отдельную доставку в группу или ЛС. Уникальный `deduplication_key` исключает повторное планирование; `claimed_until`, `status`, `attempt_count` и `next_attempt_at` нужны worker для конкуренции и retry. Точное отсутствие повторной отправки после сетевого сбоя Telegram невозможно гарантировать без idempotency в Bot API: worker использует сохранённое состояние и lease, чтобы свести повтор к минимуму.

Все datetime хранятся как timezone-aware. Бизнес-даты рассчитываются в `Europe/Moscow`; дедлайн — 23:59:59 указанного дня. PostgreSQL — постоянный источник данных; Redis хранит только FSM и краткоживущие блокировки.

Бот использует только long polling; перед переходом на webhook его необходимо остановить.
