from calendar_integration.ics import load_events


URL = (
    "https://calendar.google.com/calendar/ical/"
    "ru.russian%23holiday%40group.v.calendar.google.com/"
    "public/basic.ics"
)

events = load_events(
    URL,
    "2026-12-01T00:00:00+04:00",
    "2027-04-01T00:00:00+04:00",
)

for event in events:
    print(event.to_dict())

print(f"\nВсего событий: {len(events)}")
