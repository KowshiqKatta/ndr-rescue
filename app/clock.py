"""India business calendar; private evaluation can freeze the reference day."""
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
reference_day = ContextVar("reference_day", default=None)


def today_ist():
    return reference_day.get() or datetime.now(IST).date()
