"""Generate demo SVGs from the actual message renderers; no Telegram API calls."""

import argparse
import re
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.sax.saxutils import escape

from app.bot.keyboards import card
from app.bot.renderers import task_card
from app.domain.enums import TaskPriority, TaskStatus
from app.scheduler.render import digest_text
from app.utils.datetime import MOSCOW, due_at_moscow

ROOT = Path(__file__).resolve().parents[1]
PREVIEWS = ROOT / "docs" / "previews"
NOW = datetime(2026, 9, 21, 9, tzinfo=MOSCOW)


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def plain_text(markup):
    parser = PlainText()
    parser.feed(markup)
    return "".join(parser.parts)


def task(task_id, title, day, status=TaskStatus.NEW, priority=TaskPriority.NORMAL):
    return SimpleNamespace(
        id=task_id,
        title=title,
        description="Проверить план и согласовать с командой." if task_id == 42 else None,
        priority=priority,
        status=status,
        due_at=due_at_moscow(day),
        created_at=datetime(2026, 9, 18, tzinfo=MOSCOW),
        creator=SimpleNamespace(username="demo_author", telegram_user_id=1),
        assignees=[
            SimpleNamespace(user=SimpleNamespace(username="demo_worker", telegram_user_id=2))
        ],
        recurrence_series=None,
    )


# Font-independent SVG icons keep the mockups legible even without color emoji fonts.
ICONS = {
    "🟠": ("●", "#f6a64f"),
    "🔴": ("●", "#fb6b79"),
    "⚪": ("●", "#d8e2eb"),
    "🔵": ("●", "#67c1ff"),
    "▶️": ("▶", "#9ad7ff"),
    "✅": ("✓", "#79d7a1"),
    "⚠️": ("!", "#ffd278"),
    "✏️": ("✎", "#9ad7ff"),
    "📅": ("▪", "#8ec9f4"),
    "👤": ("●", "#9ad7ff"),
    "❌": ("×", "#fb909d"),
    "📋": ("▣", "#b3d4ef"),
    "⏳": ("●", "#ffd278"),
}
ICON_PATTERN = re.compile("|".join(map(re.escape, ICONS)))


def styled_text(value):
    parts = []
    cursor = 0
    for match in ICON_PATTERN.finditer(value):
        parts.append(escape(value[cursor : match.start()]))
        symbol, color = ICONS[match.group()]
        parts.append(f'<tspan fill="{color}">{symbol}</tspan>')
        cursor = match.end()
    parts.append(escape(value[cursor:]))
    return "".join(parts)


def text(x, y, value, *, size=17, weight=400, color="#e2edf8", anchor="start"):
    return (
        f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" '
        f'fill="{color}" text-anchor="{anchor}">{styled_text(value)}</text>'
    )


def frame(message, buttons, subtitle, title_line=None):
    """Style locally rendered messages as readable chat-style presentation mockups."""
    width = 660
    card_x, card_width = 28, width - 56
    y = 164
    body = []
    for index, line in enumerate(message.splitlines()):
        if not line:
            y += 14
            continue
        heading = (
            index == 0
            or line == title_line
            or line.startswith(("🔴 Просроченные", "⏳ До конца", "📅 На завтра"))
        )
        body.append(
            text(card_x + 24, y, line, size=19 if heading else 17, weight=700 if heading else 400)
        )
        y += 27
    y += 10
    bubble_bottom = y
    for row in buttons:
        gap = 8
        button_width = (card_width - 12 - (len(row) - 1) * gap) / len(row)
        for i, label in enumerate(row):
            x = card_x + 6 + i * (button_width + gap)
            body.append(
                f'<rect x="{x}" y="{y}" width="{button_width}" height="43" rx="8" '
                'fill="#294563" stroke="#385775"/>'
            )
            body.append(
                text(
                    x + button_width / 2,
                    y + 27,
                    label,
                    size=15,
                    weight=600,
                    color="#d5ecff",
                    anchor="middle",
                )
            )
        y += 51
    height = y + 58
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img">',
        f"<title>{escape(subtitle)}. Демо-макет: вымышленные данные, не скриншот Telegram.</title>",
        '<g font-family="DejaVu Sans, Arial, sans-serif">',
        f'<rect width="{width}" height="{height}" rx="16" fill="#141e2d"/>',
        '<rect x="0" y="0" width="660" height="76" rx="16" fill="#25364b"/>',
        '<circle cx="40" cy="38" r="22" fill="#4385ae"/>',
        text(40, 45, "T", size=22, weight=700, anchor="middle"),
        text(75, 33, "Telegram Task Bot", size=21, weight=700),
        text(75, 54, subtitle, size=14, color="#afc7dc"),
        text(630, 32, "ДЕМО", size=13, weight=700, color="#82c5ff", anchor="end"),
        text(
            330,
            102,
            "21 сентября 2026 · вымышленные данные",
            size=13,
            color="#b4c6d9",
            anchor="middle",
        ),
        f'<rect x="{card_x}" y="119" width="{card_width}" height="{bubble_bottom - 119}" '
        'rx="14" fill="#20354b"/>',
        text(card_x + 24, 140, "Task Bot", size=14, weight=700, color="#83cfff"),
        *body,
        text(
            330,
            height - 23,
            "ДЕМО-МАКЕТ · не фактический скриншот Telegram",
            size=13,
            color="#adbed0",
            anchor="middle",
        ),
        "</g>",
        "</svg>",
    ]
    return "\n".join(svg) + "\n"


def generate():
    active = task(42, "Подготовить отчёт", date(2026, 9, 22), priority=TaskPriority.HIGH)
    with patch("app.bot.renderers.now_moscow", return_value=NOW):
        body = plain_text(task_card(active))
    keyboard = [
        [button.text for button in row] for row in card(active.id, active.status).inline_keyboard
    ]
    digest = digest_text(
        [
            task(38, "Проверить остатки", date(2026, 9, 20)),
            task(41, "Сверить список", date(2026, 9, 21), TaskStatus.IN_PROGRESS),
            active,
        ],
        NOW,
    )
    return {
        "task-card.svg": frame(body, keyboard, "Карточка задачи · пример", active.title),
        "daily-summary.svg": frame(digest, [], "Утренняя сводка · 09:00 МСК"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare with committed SVGs")
    args = parser.parse_args()
    outputs = generate()
    if args.check:
        stale = [
            name
            for name, value in outputs.items()
            if not (PREVIEWS / name).is_file()
            or (PREVIEWS / name).read_text(encoding="utf-8") != value
        ]
        if stale:
            parser.exit(1, "Regenerate previews: " + ", ".join(stale) + "\n")
        print("Demo previews are up to date.")
        return
    PREVIEWS.mkdir(parents=True, exist_ok=True)
    for name, content in outputs.items():
        (PREVIEWS / name).write_text(content, encoding="utf-8", newline="\n")
        print(name)


if __name__ == "__main__":
    main()
