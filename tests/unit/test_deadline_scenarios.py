from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram import Bot, Dispatcher, F, Router
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import Chat, Message, Update, User

from app.bot.handlers.actions import deadline_input as reschedule_input
from app.bot.handlers.wizard import deadline_input, recurrence_end_input
from app.bot.renderers import task_card
from app.bot.states import TaskAction, TaskWizard
from app.domain.enums import RecurrenceUnit, TaskEventType, TaskPriority, TaskStatus
from app.domain.exceptions import PermissionDenied
from app.scheduler.render import digest_text
from app.services.task_service import TaskService
from app.utils.datetime import MOSCOW, due_at_moscow

NOW = datetime(2028, 2, 28, 12, 0, tzinfo=MOSCOW)


@pytest.fixture
def frozen_clock(monkeypatch):
    monkeypatch.setattr("app.bot.common.now_moscow", lambda: NOW)
    monkeypatch.setattr("app.bot.renderers.now_moscow", lambda: NOW)
    monkeypatch.setattr("app.services.task_service.now_moscow", lambda: NOW)


@pytest.fixture
async def offline_dispatcher(monkeypatch):
    """Use real handlers/FSM with a local message sink; any API request is a failure."""
    bot = Bot(token="123456:abcdefghijklmnopqrstuvwxyzABCDE")
    dispatcher = Dispatcher(storage=MemoryStorage())
    router = Router()
    router.message.register(deadline_input, TaskWizard.deadline, F.text)
    router.message.register(recurrence_end_input, TaskWizard.recurrence_end, F.text)
    router.message.register(reschedule_input, TaskAction.deadline, F.text)
    dispatcher.include_router(router)
    answer = AsyncMock()
    monkeypatch.setattr(Message, "answer", answer)
    send = AsyncMock()
    monkeypatch.setattr(Bot, "send_message", send)
    monkeypatch.setattr(
        bot.session,
        "make_request",
        AsyncMock(side_effect=AssertionError("Unexpected Telegram API")),
    )
    state = dispatcher.fsm.get_context(bot=bot, chat_id=-1001, user_id=45)
    sequence = iter(range(1, 100))

    async def feed(text):
        n = next(sequence)
        message = Message(
            message_id=n,
            date=NOW.astimezone(UTC),
            chat=Chat(id=-1001, type="supergroup"),
            from_user=User(id=45, is_bot=False, first_name="Demo", username="demo_author"),
            text=text,
        )
        await dispatcher.feed_update(bot, Update(update_id=n, message=message))

    try:
        yield dispatcher, state, feed, answer, send
    finally:
        await dispatcher.storage.close()
        await bot.session.close()


@pytest.mark.asyncio
async def test_wizard_deadline_invalid_then_leap_day(frozen_clock, offline_dispatcher):
    _, state, feed, answer, _ = offline_dispatcher
    await state.set_state(TaskWizard.deadline)
    for invalid in ("27.02.2028", "30.02.2028", "29/02/2028"):
        await feed(invalid)
        assert await state.get_state() == TaskWizard.deadline.state
        assert "due_at" not in await state.get_data()

    await feed("29.02.2028")
    assert await state.get_state() == TaskWizard.recurrence_choice.state
    due_at = datetime.fromisoformat((await state.get_data())["due_at"])
    assert due_at == datetime(2028, 2, 29, 23, 59, 59, tzinfo=MOSCOW)
    assert due_at.utcoffset() == timedelta(hours=3)
    assert answer.await_args.args[0] == "Повторять задачу?"


@pytest.mark.asyncio
async def test_recurrence_cannot_end_before_first_deadline(frozen_clock, offline_dispatcher):
    _, state, feed, answer, _ = offline_dispatcher
    await state.set_state(TaskWizard.recurrence_end)
    await state.update_data(
        due_at=due_at_moscow(date(2028, 3, 1)).isoformat(),
        interval_value=1,
        interval_unit=RecurrenceUnit.DAYS.value,
        title="Демо",
        description=None,
        priority=TaskPriority.NORMAL.value,
        creator_username="demo_author",
        creator_telegram_id=45,
        assignee_usernames=["demo_worker"],
    )
    await feed("29.02.2028")
    assert await state.get_state() == TaskWizard.recurrence_end.state
    assert "recurrence" not in await state.get_data()
    assert "не раньше первого дедлайна" in answer.await_args.args[0]
    await feed("01.03.2028")
    assert await state.get_state() == TaskWizard.preview.state
    assert (await state.get_data())["recurrence"]["end_date"] == "01.03.2028"
    assert "Дедлайн: 01.03.2028, 23:59" in answer.await_args.args[0]


@pytest.mark.asyncio
async def test_reschedule_handler_rejects_bad_date_then_updates(frozen_clock, offline_dispatcher):
    dispatcher, state, feed, answer, send = offline_dispatcher
    old_due = due_at_moscow(date(2028, 2, 28))
    tasks = SimpleNamespace(
        get=AsyncMock(return_value=SimpleNamespace(due_at=old_due)),
        resolve_deadline=AsyncMock(),
    )
    publisher = SimpleNamespace(refresh=AsyncMock())
    dispatcher["task_service"] = tasks
    dispatcher["card_publisher"] = publisher
    dispatcher["settings"] = SimpleNamespace(allowed_chat_id=-1001)
    await state.set_state(TaskAction.deadline)
    await state.update_data(task_id=42)

    await feed("27.02.2028")
    tasks.resolve_deadline.assert_not_awaited()
    publisher.refresh.assert_not_awaited()
    send.assert_not_awaited()
    assert await state.get_state() == TaskAction.deadline.state

    await feed("01.03.2028")
    tasks.resolve_deadline.assert_awaited_once_with(42, 45, due_at_moscow(date(2028, 3, 1)))
    publisher.refresh.assert_awaited_once_with(42)
    assert "Было: 28.02.2028, 23:59" in send.await_args.args[1]
    assert "Стало: 01.03.2028, 23:59" in send.await_args.args[1]
    assert answer.await_args.args[0] == "Дедлайн изменён."
    assert await state.get_state() is None


class FakeSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    def begin(self):
        return self


@pytest.mark.asyncio
async def test_reschedule_waiting_restores_status_and_records_events(frozen_clock, monkeypatch):
    old_due = due_at_moscow(date(2028, 2, 28))
    new_due = due_at_moscow(date(2028, 3, 1))
    task = SimpleNamespace(
        id=42,
        status=TaskStatus.WAITING_AUTHOR,
        previous_status=TaskStatus.IN_PROGRESS,
        unable_reason="Демо",
        unable_actor_user_id=2,
        due_at=old_due,
    )
    notifications = SimpleNamespace(reschedule_task=AsyncMock())
    service = TaskService(FakeSession, -1001, 999, None, lambda _: notifications)
    monkeypatch.setattr(service, "_task", AsyncMock(return_value=task))
    monkeypatch.setattr(service, "_actor", AsyncMock(return_value=SimpleNamespace(id=1)))
    event = AsyncMock()
    monkeypatch.setattr(service, "_event", event)
    monkeypatch.setattr(service, "_sync_series", AsyncMock())
    monkeypatch.setattr(service, "get", AsyncMock(return_value=task))
    monkeypatch.setattr(service.permissions, "can_reschedule", AsyncMock(return_value=True))

    result = await service.resolve_deadline(42, 45, new_due.astimezone(UTC))
    assert result.due_at == new_due
    assert result.status == TaskStatus.IN_PROGRESS
    assert result.previous_status is None and result.unable_reason is None
    assert result.unable_actor_user_id is None
    assert [call.args[3] for call in event.await_args_list] == [
        TaskEventType.DEADLINE_CHANGED,
        TaskEventType.TASK_RESOLVED,
    ]
    assert event.await_args_list[0].args[4] == {
        "old": old_due.isoformat(),
        "new": new_due.isoformat(),
    }
    notifications.reschedule_task.assert_awaited_once_with(42)


@pytest.mark.asyncio
async def test_reschedule_denied_does_not_change_deadline(frozen_clock, monkeypatch):
    due = due_at_moscow(date(2028, 2, 28))
    task = SimpleNamespace(id=42, due_at=due, status=TaskStatus.NEW)
    notifications = SimpleNamespace(reschedule_task=AsyncMock())
    service = TaskService(FakeSession, -1001, 999, None, lambda _: notifications)
    monkeypatch.setattr(service, "_task", AsyncMock(return_value=task))
    monkeypatch.setattr(service.permissions, "can_reschedule", AsyncMock(return_value=False))
    event = AsyncMock()
    monkeypatch.setattr(service, "_event", event)
    with pytest.raises(PermissionDenied):
        await service.resolve_deadline(42, 45, due_at_moscow(date(2028, 3, 1)))
    assert task.due_at == due
    event.assert_not_awaited()
    notifications.reschedule_task.assert_not_awaited()


@pytest.mark.asyncio
async def test_repeated_deadline_submission_is_idempotent(frozen_clock, monkeypatch):
    due = due_at_moscow(date(2028, 3, 1))
    task = SimpleNamespace(id=42, due_at=due, status=TaskStatus.NEW)
    notifications = SimpleNamespace(reschedule_task=AsyncMock())
    service = TaskService(FakeSession, -1001, 999, None, lambda _: notifications)
    monkeypatch.setattr(service, "_task", AsyncMock(return_value=task))
    monkeypatch.setattr(service, "get", AsyncMock(return_value=task))
    monkeypatch.setattr(service, "_actor", AsyncMock())
    event = AsyncMock()
    sync_series = AsyncMock()
    monkeypatch.setattr(service, "_event", event)
    monkeypatch.setattr(service, "_sync_series", sync_series)
    monkeypatch.setattr(service.permissions, "can_reschedule", AsyncMock(return_value=True))

    # The same Moscow deadline expressed as UTC is the same instant.
    result = await service.resolve_deadline(42, 45, due.astimezone(UTC))

    assert result is task
    assert task.due_at == due
    service._actor.assert_not_awaited()
    event.assert_not_awaited()
    sync_series.assert_not_awaited()
    notifications.reschedule_task.assert_not_awaited()


def fixture_task(task_id, day, status=TaskStatus.NEW):
    return SimpleNamespace(
        id=task_id,
        title=f"Демо {task_id}",
        description=None,
        status=status,
        priority=TaskPriority.NORMAL,
        due_at=due_at_moscow(day).astimezone(UTC),
        created_at=datetime(2028, 2, 20, tzinfo=MOSCOW),
        assignees=[
            SimpleNamespace(user=SimpleNamespace(username="demo_worker", telegram_user_id=2))
        ],
        creator=SimpleNamespace(username="demo_author", telegram_user_id=1),
        recurrence_series=None,
    )


@pytest.mark.parametrize("status", list(TaskStatus))
def test_overdue_card_labels_only_active_tasks(frozen_clock, status):
    item = fixture_task(1, date(2028, 2, 27), status)
    assert ("🔴 Просрочена" in task_card(item)) == (
        status in (TaskStatus.NEW, TaskStatus.IN_PROGRESS)
    )


def test_digest_buckets_roll_over_at_moscow_midnight():
    tasks = [
        fixture_task(8, date(2028, 2, 27)),
        fixture_task(3, date(2028, 2, 27), TaskStatus.IN_PROGRESS),
        fixture_task(4, date(2028, 2, 28)),
        fixture_task(5, date(2028, 2, 29)),
        fixture_task(6, date(2028, 3, 1)),
        fixture_task(9, date(2028, 2, 27), TaskStatus.COMPLETED),
        fixture_task(10, date(2028, 2, 28), TaskStatus.CANCELLED),
        fixture_task(11, date(2028, 2, 29), TaskStatus.WAITING_AUTHOR),
    ]
    text = digest_text(tasks, datetime(2028, 2, 28, 20, 59, tzinfo=UTC))
    assert "Просроченные — 2" in text
    assert text.index("#3 ") < text.index("#8 ") < text.index("#4 ") < text.index("#5 ")
    assert "До конца сегодняшнего дня — 1" in text
    assert "На завтра — 1" in text
    assert all(f"#{task_id} " not in text for task_id in (6, 9, 10, 11))

    next_day = digest_text(tasks, datetime(2028, 2, 28, 21, 0, tzinfo=UTC))
    assert "Просроченные — 3" in next_day
    assert "До конца сегодняшнего дня — 1" in next_day
    assert "На завтра — 1" in next_day
    assert "#6 " in next_day


def test_rescheduled_task_moves_from_overdue_to_tomorrow(frozen_clock):
    task = fixture_task(42, date(2028, 2, 27))
    assert "Просроченные — 1" in digest_text([task], NOW)
    task.due_at = due_at_moscow(date(2028, 2, 29))
    digest = digest_text([task], NOW)
    assert "Просроченные — 0" in digest
    assert "На завтра — 1" in digest
    assert "Просрочена" not in task_card(task)
