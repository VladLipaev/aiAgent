"""Клиент Google Calendar API."""
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build


SCOPES = ["https://www.googleapis.com/auth/calendar.events"]


def get_service(credentials_path, token_path):
    """Авторизоваться в Google и вернуть Calendar API service."""

    credentials_path = Path(credentials_path)
    token_path = Path(token_path)

    if not credentials_path.is_file():
        raise FileNotFoundError(
            f"OAuth credentials не найдены: {credentials_path}"
        )

    credentials = None

    if token_path.is_file() and token_path.stat().st_size > 0:
        credentials = Credentials.from_authorized_user_file(
            str(token_path),
            SCOPES,
        )

    if credentials and credentials.expired and credentials.refresh_token:
        credentials.refresh(Request())

    if not credentials or not credentials.valid:
        flow = InstalledAppFlow.from_client_secrets_file(
            str(credentials_path),
            SCOPES,
        )
        credentials = flow.run_local_server(port=0)

    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(credentials.to_json(), encoding="utf-8")

    return build(
        "calendar",
        "v3",
        credentials=credentials,
        cache_discovery=False,
    )


def event_data(event):
    """Преобразовать событие Google Calendar в словарь."""

    start = event.get("start", {})
    end = event.get("end", {})

    return {
        "id": event.get("id"),
        "summary": event.get("summary", "Без названия"),
        "description": event.get("description", ""),
        "location": event.get("location", ""),
        "start": start.get("dateTime", start.get("date")),
        "end": end.get("dateTime", end.get("date")),
        "html_link": event.get("htmlLink"),
    }


def event_time(value):
    """Подготовить дату или дату со временем для Google Calendar."""

    if not value:
        raise ValueError("Дата и время события не могут быть пустыми.")

    if len(value) == 10:
        return {"date": value}

    return {"dateTime": value}


def list_events(service, time_min, time_max, query=None, max_results=50):
    """Получить события основного календаря за указанный период."""

    if not 1 <= max_results <= 2500:
        raise ValueError("max_results должен быть от 1 до 2500")

    if time_min >= time_max:
        raise ValueError("Начало периода должно быть раньше конца")

    params = {
        "calendarId": "primary",
        "timeMin": time_min,
        "timeMax": time_max,
        "maxResults": max_results,
        "singleEvents": True,
        "orderBy": "startTime",
    }

    if query:
        params["q"] = query

    events = []

    while True:
        response = service.events().list(**params).execute()

        events.extend(
            event_data(event)
            for event in response.get("items", [])
        )

        page_token = response.get("nextPageToken")

        if not page_token:
            break

        params["pageToken"] = page_token

    return events


def create_event(
    service,
    summary,
    start,
    end,
    description="",
    location="",
):
    """Создать событие в основном календаре."""

    if not summary.strip():
        raise ValueError("Название события не может быть пустым.")

    body = {
        "summary": summary,
        "description": description,
        "location": location,
        "start": event_time(start),
        "end": event_time(end),
    }

    event = service.events().insert(
        calendarId="primary",
        body=body,
    ).execute()

    return event_data(event)


def update_event(
    service,
    event_id,
    summary=None,
    start=None,
    end=None,
    description=None,
    location=None,
):
    """Изменить существующее событие."""

    body = {}

    if summary is not None:
        if not summary.strip():
            raise ValueError("Название события не может быть пустым.")
        body["summary"] = summary

    if start is not None:
        body["start"] = event_time(start)

    if end is not None:
        body["end"] = event_time(end)

    if description is not None:
        body["description"] = description

    if location is not None:
        body["location"] = location

    if not body:
        raise ValueError("Не указаны поля для изменения.")

    event = service.events().patch(
        calendarId="primary",
        eventId=event_id,
        body=body,
    ).execute()

    return event_data(event)


def delete_event(service, event_id):
    """Удалить событие из основного календаря."""

    service.events().delete(
        calendarId="primary",
        eventId=event_id,
    ).execute()

    return True
