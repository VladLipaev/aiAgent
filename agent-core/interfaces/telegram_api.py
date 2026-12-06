"""Общий клиент Telegram Bot API."""
import json
from urllib.request import Request, urlopen


def create_api(cfg):
    """Создать функцию для вызова методов Telegram Bot API."""

    token = cfg.get("TELEGRAM_TOKEN")

    if not token:
        raise ValueError("Не задан TELEGRAM_TOKEN")

    def api(method, body):
        req = Request(
            f"https://api.telegram.org/bot{token}/{method}",
            json.dumps(body).encode(),
            {"Content-Type": "application/json"},
        )

        with urlopen(req, timeout=35) as response:
            result = json.load(response)

        if not result["ok"]:
            raise ValueError("Telegram API rejected request")

        return result["result"]

    return api
