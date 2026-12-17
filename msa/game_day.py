"""Date boundaries for the mainland server. Log times are local wall times."""

from datetime import datetime, timedelta, timezone

CN = timezone(timedelta(hours=8))
RESET = timedelta(hours=4)


def start(now=None):
    here = (now or datetime.now()).astimezone(CN)
    morning = (here - RESET).replace(hour=4, minute=0, second=0, microsecond=0)
    return morning.astimezone().replace(tzinfo=None)
