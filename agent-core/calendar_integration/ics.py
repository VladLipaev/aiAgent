"""Работа с внешними календарями в формате ICS."""

from datetime import date, datetime
from urllib.request import Request, urlopen

import icalendar
import recurring_ical_events

from calendar_integration.models import CalendarEvent


def fetch_calendar(url):
    """Загрузить содержимое ICS-календаря."""

    if not url.startswith("https://"):
        raise ValueError("Разрешены только HTTPS-ссылки.")

    request = Request(
        url,
        headers={"User-Agent": "PersonalAIAssistant/1.0"},
    )

    with urlopen(request, timeout=15) as response:
        content = response.read(10 * 1024 * 1024 + 1)

    if len(content) > 10 * 1024 * 1024:
        raise ValueError("ICS-календарь превышает допустимый размер 10 МБ.")

    return content


def parse_calendar(content):
    """Разобрать содержимое ICS-календаря."""

    return icalendar.Calendar.from_ical(content)


def parse_datetime(value):
    """Преобразовать дату или дату со временем в строку."""

    if isinstance(value, datetime):
        return value.isoformat()

    if isinstance(value, date):
        return value.isoformat()

    raise ValueError(f"Неизвестный формат даты: {value}")


def get_events(calendar, time_min, time_max):
    """Получить события календаря за указанный период."""

    start = datetime.fromisoformat(
        time_min.replace("Z", "+00:00")
    )
    end = datetime.fromisoformat(
        time_max.replace("Z", "+00:00")
    )

    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("Даты должны содержать часовой пояс.")

    if start >= end:
        raise ValueError("Начало периода должно быть раньше конца.")

    events = recurring_ical_events.of(calendar).between(start, end)

    result = []

    for event in events:
        event_start = event.get("DTSTART")
        event_end = event.get("DTEND")

        if event_start is None:
            continue

        start_value = event_start.dt
        end_value = event_end.dt if event_end else start_value

        result.append(
            CalendarEvent(
                id=str(event.get("UID", "")),
                summary=str(event.get("SUMMARY", "Без названия")),
                description=str(event.get("DESCRIPTION", "")),
                location=str(event.get("LOCATION", "")),
                start=parse_datetime(start_value),
                end=parse_datetime(end_value),
                source="external",
            )
        )

    result.sort(key=lambda event: event.start)

    return result


def load_events(url, time_min, time_max):
    """Загрузить внешний календарь и получить события за период."""

    content = fetch_calendar(url)
    calendar = parse_calendar(content)

    return get_events(calendar, time_min, time_max)
