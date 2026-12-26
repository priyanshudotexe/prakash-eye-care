"""Settings the hospital may want to change."""
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))

OPD_MINUTES = 15
CATARACT_MINUTES = 45
POST_SURGERY_DAYS = 90
CALLBACK_MINUTES = 30
VISIT_HOURS = 3         # callers are told a visit can take up to this long
GLAUCOMA_AGE = 60
GLAUCOMA_LISTED_DAYS = 90
GLAUCOMA_AGE_DAYS = 365
FOLLOW_UP_MARGIN_DAYS = 7    # a visit this many days early still counts as the check-up
CALL_HOURS = (10, 18)
MAX_ATTEMPTS = 3


def now_ist() -> datetime:
    return datetime.now(IST).replace(second=0, microsecond=0)
