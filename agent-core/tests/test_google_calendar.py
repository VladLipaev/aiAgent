from calendar_integration.google import get_service, list_events

service = get_service(
    ".state/google-oauth-client.json",
    ".state/google-token.json",
)

print("Авторизация успешна!")

events = list_events(
    service,
    "2026-12-06T00:00:00Z",
    "2026-12-13T00:00:00Z",
)

for event in events:
    print(event)
