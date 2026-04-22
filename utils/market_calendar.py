from datetime import date
import exchange_calendars as xcals


def is_korean_market_open(today: date | None = None) -> bool:
    cal = xcals.get_calendar("XKRX")
    check = today or date.today()
    return cal.is_session(str(check))
