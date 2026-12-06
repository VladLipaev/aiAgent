"""Общие модели событий календаря."""

from dataclasses import dataclass


@dataclass
class CalendarEvent:
    """Унифицированное представление события календаря."""

    id: str
    summary: str
    start: str
    end: str
    description: str = ""
    location: str = ""
    source: str = ""
    html_link: str | None = None

    def to_dict(self):
        """Преобразовать событие в словарь."""

        return {
            "id": self.id,
            "summary": self.summary,
            "start": self.start,
            "end": self.end,
            "description": self.description,
            "location": self.location,
            "source": self.source,
            "html_link": self.html_link,
        }
