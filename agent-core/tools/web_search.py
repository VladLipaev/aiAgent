import json
import time
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

MWMBL_URL = "https://api.mwmbl.org/api/v2/search/"

_request_lock = Lock()
_last_request_at = 0.0


def create_web_search(api_key=None):
    """Создаёт обработчик поиска через Mwmbl."""

    def web_search(query: str, max_results: int = 5) -> str:
        global _last_request_at

        query = query.strip()
        if not query:
            raise ValueError("Search query cannot be empty")

        max_results = max(1, min(int(max_results), 10))

        # Соблюдаем ограничение анонимного API: 1 запрос в секунду.
        with _request_lock:
            now = time.monotonic()
            wait = 1.0 - (now - _last_request_at)

            if wait > 0:
                time.sleep(wait)

            _last_request_at = time.monotonic()

        url = f"{MWMBL_URL}?{urlencode({'q': query})}"
        request = Request(
            url,
            headers={"Accept": "application/json"},
            method="GET",
        )

        try:
            with urlopen(request, timeout=20) as response:
                data = json.load(response)

        except HTTPError as exc:
            details = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"Mwmbl HTTP {exc.code}: {details[:500]}"
            ) from exc

        except URLError as exc:
            raise RuntimeError(
                f"Mwmbl connection error: {exc.reason}"
            ) from exc

        results = data.get("results", [])

        if not isinstance(results, list):
            raise RuntimeError("Invalid Mwmbl response: results is not a list")

        if not results:
            return f"No search results found for: {query}"

        output = [f"Search results for: {query}"]

        for index, result in enumerate(results[:max_results], start=1):
            title = result.get("title", "No title")
            url = result.get("url", "")
            content = result.get("content", "")

            output.append(
                f"{index}. {title}\n"
                f"URL: {url}\n"
                f"Description: {content}"
            )

        return "\n\n".join(output)

    return web_search
