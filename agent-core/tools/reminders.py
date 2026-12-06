"""Инструменты агента для управления напоминаниями."""
from datetime import datetime
import time as current_time

from harness import reminders as storage


def register_reminder_tools(registry, db, owner, channel, destination):
    description=(
        "ОБЯЗАТЕЛЬНО вызывай этот инструмент, когда пользователь просит "
        "создать напоминание. Не создавай напоминания самостоятельно "
        "текстом и никогда не утверждай, что напоминание создано, "
        "пока инструмент не вернул успешный результат. "
        "Инструмент сохраняет напоминание в базе данных, а отдельный "
        "планировщик отправляет его в Telegram в заданное время. "
        "Передавай remind_at в формате ISO 8601. "
        "Если дата или время неоднозначны, сначала уточни их."
)   ,
    def create_reminder(message, delay_minutes=None, remind_at=None, *,
                        minutes=None, repetition=None, time=None):
        try:
            if repetition not in (None, "single"):
                return "Доступны только одноразовые напоминания."
            if delay_minutes is not None and minutes is not None and delay_minutes != minutes:
                return "Указаны разные интервалы. Передайте только delay_minutes."
            if delay_minutes is None:
                delay_minutes = minutes
            if time is not None and (time != "now" or delay_minutes is None):
                return "Для конкретного времени укажите remind_at в формате ISO 8601."
            if delay_minutes is not None and remind_at:
                return "Укажите либо delay_minutes, либо remind_at."

            if delay_minutes is not None:
                if type(delay_minutes) is not int or delay_minutes <= 0:
                    return "Количество минут должно быть положительным целым числом."

                timestamp = int(current_time.time()) + delay_minutes * 60

            elif remind_at:
                remind_time = datetime.fromisoformat(
                    remind_at.replace("Z", "+00:00")
                )

                if remind_time.tzinfo is None:
                    remind_time = remind_time.astimezone()

                timestamp = int(remind_time.timestamp())

            else:
                return "Необходимо указать время напоминания."

            reminder_id = storage.create(
                db=db,
                owner=owner,
                channel=channel,
                destination=destination,
                message=message,
                remind_at=timestamp,
            )

            local_time = datetime.fromtimestamp(timestamp).astimezone()
            formatted = local_time.strftime("%d.%m.%Y в %H:%M")

            return (
                f"Напоминание создано. "
                f"Текст: {message}. Время: {formatted}. "
                f"ID: {reminder_id}"
            )

        except ValueError as exc:
            return f"Не удалось создать напоминание: {exc}"

    def list_reminders():
        rows = storage.get_pending(db, owner)

        if not rows:
            return "Активных напоминаний нет."

        result = ["Ваши активные напоминания:"]

        for row in rows:
            local_time = datetime.fromtimestamp(
                row["remind_at"]
            ).astimezone()

            formatted = local_time.strftime("%d.%m.%Y в %H:%M")

            result.append(
                f"ID: {row['id']}\n"
                f"Время: {formatted}\n"
                f"Текст: {row['message']}"
            )

        return "\n\n".join(result)

    def cancel_reminder(reminder_id):
        cancelled = storage.cancel(db, owner, reminder_id)

        if cancelled:
            return f"Напоминание {reminder_id} отменено."

        return (
            "Не удалось отменить напоминание. "
            "Возможно, оно не существует, уже отправлено "
            "или принадлежит другому пользователю."
        )

    registry.add(
        name="reminder_create",
        description=(
            "Создаёт напоминание и отправляет его пользователю "
            "в Telegram в заданное время. Используй, когда пользователь "
            "просит напомнить о чём-либо. "
            "Передавай remind_at в формате ISO 8601, например "
            "'2026-12-07T10:00:00'. Если часовой пояс не указан, "
            "используется локальный часовой пояс системы. "
            "Не придумывай дату и время: если они неоднозначны, "
            "уточни их у пользователя."
        ),
        schema={
            "type": "object",
            "properties": {
                "message": {
                    "type": "string",
                    "description": "Текст напоминания",
                },
                "delay_minutes": {
                    "type": "integer",
                    "description": (
                        "Через сколько минут напомнить. "
                        "Используй для относительных запросов: "
                        "«через 5 минут» — 5."
                    ),
                },
                "remind_at": {
                    "type": "string",
                    "description": (
                        "Конкретная дата и время в формате ISO 8601. "
                        "Используй, когда пользователь указал конкретное время."
                    ),
                },
            },
            "required": ["message"],
            "additionalProperties": False,
        },
        handler=create_reminder,
    )

    registry.add(
        name="reminder_list",
        description=(
            "Показывает все активные напоминания пользователя в Telegram. "
            "Используй, когда пользователь спрашивает, какие напоминания "
            "у него запланированы."
        ),
        schema={
            "type": "object",
            "properties": {},
        },
        handler=list_reminders,
    )

    registry.add(
        name="reminder_cancel",
        description=(
            "Отменяет активное напоминание по его ID. "
            "Сначала получи ID через reminder_list, если пользователь "
            "не указал его явно."
        ),
        schema={
            "type": "object",
            "properties": {
                "reminder_id": {
                    "type": "string",
                    "description": "ID напоминания",
                },
            },
            "required": ["reminder_id"],
        },
        handler=cancel_reminder,
    )
