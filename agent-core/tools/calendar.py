"""Инструменты агента для работы с календарями."""

def register_calendar_tools(registry, service):
    """Зарегистрировать инструменты Google Calendar."""
    from calendar_integration import google

    def list_calendar_events(time_min, time_max, query=None, max_results=50):
        events = google.list_events(
            service,
            time_min,
            time_max,
            query,
            max_results,
        )

        if not events:
            return "В указанном периоде событий нет."

        result = ["События календаря:"]

        for event in events:
            result.append(
                f"ID: {event['id']}\n"
                f"Название: {event['summary']}\n"
                f"Начало: {event['start']}\n"
                f"Конец: {event['end']}\n"
                f"Описание: {event['description']}\n"
                f"Место: {event['location']}\n"
                f"Ссылка: {event['html_link']}"
            )

        return "\n\n".join(result)

    def create_calendar_event(
        summary,
        start,
        end,
        description="",
        location="",
    ):
        event = google.create_event(
            service,
            summary,
            start,
            end,
            description,
            location,
        )

        return (
            f"Событие создано.\n"
            f"Название: {event['summary']}\n"
            f"Начало: {event['start']}\n"
            f"Конец: {event['end']}\n"
            f"ID: {event['id']}\n"
            f"Ссылка: {event['html_link']}"
        )

    def update_calendar_event(
        event_id,
        summary=None,
        start=None,
        end=None,
        description=None,
        location=None,
    ):
        event = google.update_event(
            service,
            event_id,
            summary,
            start,
            end,
            description,
            location,
        )

        return (
            f"Событие обновлено.\n"
            f"Название: {event['summary']}\n"
            f"Начало: {event['start']}\n"
            f"Конец: {event['end']}\n"
            f"ID: {event['id']}\n"
            f"Ссылка: {event['html_link']}"
        )

    def delete_calendar_event(event_id):
        google.delete_event(service, event_id)
        return f"Событие с ID {event_id} удалено."

    registry.add(
        name="calendar_list_events",
        description=(
            "Получить события личного Google Calendar за период. "
            "Используй, когда пользователь спрашивает о своём расписании. "
            "Передавай time_min и time_max в формате RFC3339, "
            "например 2026-12-07T00:00:00+04:00. "
            "Можно дополнительно указать поисковый запрос query."
        ),
        schema={
            "type": "object",
            "properties": {
                "time_min": {
                    "type": "string",
                    "description": "Начало периода в формате RFC3339",
                },
                "time_max": {
                    "type": "string",
                    "description": "Конец периода в формате RFC3339",
                },
                "query": {
                    "type": "string",
                    "description": "Необязательный текст для поиска событий",
                },
                "max_results": {
                    "type": "integer",
                    "description": "Максимальное количество событий (1–2500)",
                },
            },
            "required": ["time_min", "time_max"],
            "additionalProperties": False,
        },
        handler=list_calendar_events,
    )

    registry.add(
        name="calendar_create_event",
        description=(
            "Создать событие в личном Google Calendar. "
            "Используй, когда пользователь просит добавить событие. "
            "Не придумывай дату, время или продолжительность. "
            "Если важных данных не хватает, сначала уточни их. "
            "Для событий на весь день используй YYYY-MM-DD. "
            "Для событий со временем используй RFC3339 "
            "с часовым поясом, например 2026-12-07T10:00:00+04:00."
        ),
        schema={
            "type": "object",
            "properties": {
                "summary": {
                    "type": "string",
                    "description": "Название события",
                },
                "start": {
                    "type": "string",
                    "description": "Дата и время начала",
                },
                "end": {
                    "type": "string",
                    "description": "Дата и время окончания",
                },
                "description": {
                    "type": "string",
                    "description": "Описание события",
                },
                "location": {
                    "type": "string",
                    "description": "Место проведения",
                },
            },
            "required": ["summary", "start", "end"],
            "additionalProperties": False,
        },
        handler=create_calendar_event,
    )

    registry.add(
        name="calendar_update_event",
        description=(
            "Изменить существующее событие Google Calendar. "
            "Для поиска нужного события сначала используй "
            "calendar_list_events и получи его точный ID. "
            "Передавай только те поля, которые пользователь попросил изменить. "
            "Не изменяй остальные поля. "
            "Не придумывай новые значения."
        ),
        schema={
            "type": "object",
            "properties": {
                "event_id": {
                    "type": "string",
                    "description": "ID существующего события",
                },
                "summary": {"type": "string"},
                "start": {"type": "string"},
                "end": {"type": "string"},
                "description": {"type": "string"},
                "location": {"type": "string"},
            },
            "required": ["event_id"],
            "additionalProperties": False,
        },
        handler=update_calendar_event,
    )

    registry.add(
        name="calendar_delete_event",
        description=(
            "Удалить событие из Google Calendar. "
            "Сначала найди событие через calendar_list_events "
            "и получи точный ID. Удаляй событие только тогда, "
            "когда пользователь явно попросил его удалить. "
            "Не выбирай событие самостоятельно, если есть неоднозначность."
        ),
        schema={
            "type": "object",
            "properties": {
                "event_id": {
                    "type": "string",
                    "description": "ID события для удаления",
                },
            },
            "required": ["event_id"],
            "additionalProperties": False,
        },
        handler=delete_calendar_event,
    )

def register_external_calendar_tools(registry, calendar_url):
    """Зарегистрировать инструменты внешнего календаря."""

    def list_external_calendar_events(time_min, time_max):
        if not calendar_url:
            raise ValueError("URL внешнего календаря не настроен.")

        try:
            from calendar_integration import ics
        except ModuleNotFoundError as exc:
            raise RuntimeError("Установите зависимости из agent-core/requirements-calendar.txt.") from exc

        events = ics.load_events(
            calendar_url,
            time_min,
            time_max,
        )

        if not events:
            return "Во внешнем календаре событий за указанный период нет."

        result = ["События внешнего календаря:"]

        for event in events:
            result.append(
                f"ID: {event.id}\n"
                f"Название: {event.summary}\n"
                f"Начало: {event.start}\n"
                f"Конец: {event.end}\n"
                f"Описание: {event.description}\n"
                f"Место: {event.location}\n"
                f"Источник: {event.source}"
            )

        return "\n\n".join(result)

    registry.add(
        name="external_calendar_list_events",
        description=(
            "Получить события внешнего календаря, например государственные "
            "праздники и выходные. Используй, когда пользователь спрашивает "
            "о праздниках или событиях во внешнем календаре. "
            "Это отдельный календарь, не личное расписание пользователя. "
            "Календарь доступен только для чтения: нельзя создавать, "
            "изменять или удалять его события. "
            "Передавай time_min и time_max в формате RFC3339 "
            "с часовым поясом, например 2026-12-07T00:00:00+04:00."
        ),
        schema={
            "type": "object",
            "properties": {
                "time_min": {
                    "type": "string",
                    "description": "Начало периода в формате RFC3339",
                },
                "time_max": {
                    "type": "string",
                    "description": "Конец периода в формате RFC3339",
                },
            },
            "required": ["time_min", "time_max"],
            "additionalProperties": False,
        },
        handler=list_external_calendar_events,
    )
