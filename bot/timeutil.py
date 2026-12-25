"""Time zone and posting-slot helpers (any IANA time zone; Asia/Kolkata by default)."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
_UTC = timezone.utc


_IST = timezone(timedelta(hours=5, minutes=30), "IST")


def get_tz(name: str | None) -> tzinfo:
    name = (name or "Asia/Kolkata").strip()
    try:
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - tzdata missing on Windows, or a typo
        if name in ("Asia/Kolkata", "Asia/Calcutta", "IST"):
            return _IST  # India has no daylight saving: a fixed offset is exact
        try:
            return ZoneInfo("Asia/Kolkata") if name == "Asia/Kolkata" else (datetime.now().astimezone().tzinfo or _UTC)
        except Exception:  # noqa: BLE001
            return datetime.now().astimezone().tzinfo or _UTC


def label(cfg: dict, dt: datetime | None = None) -> str:
    zone = tz(cfg)
    if dt is not None:
        return dt.astimezone(zone).tzname() or str(cfg.get("timezone", ""))
    return datetime.now(zone).tzname() or str(cfg.get("timezone", ""))


def tz(cfg: dict) -> tzinfo:
    return get_tz(cfg.get("timezone") or cfg.get("schedule", {}).get("timezone"))


def now(cfg: dict) -> datetime:
    return datetime.now(tz(cfg))


def _norm_day(d: str) -> str:
    return str(d).strip()[:3].title()


def post_days(cfg: dict) -> list[str]:
    return [_norm_day(d) for d in cfg["week"].get("post_days") or []]


def parse_hhmm(s: str) -> time:
    hh, mm = str(s).strip().split(":")
    return time(int(hh), int(mm))


def time_for_day(d: date, cfg: dict) -> time:
    return parse_hhmm(cfg["week"]["post_times"].get(DAYS[d.weekday()], "10:00"))


def slot_for(d: date, cfg: dict) -> datetime | None:
    """Posting datetime for a calendar date, or None if that weekday is not a posting day."""
    if DAYS[d.weekday()] not in post_days(cfg):
        return None
    return datetime.combine(d, time_for_day(d, cfg), tzinfo=tz(cfg))


def calendar_slot(d: date, cfg: dict) -> datetime:
    """A varied slot on any calendar day, including non-standard posting weekdays."""
    try:
        base = datetime.combine(d, time_for_day(d, cfg), tzinfo=tz(cfg))
    except (ValueError, KeyError, TypeError):
        base = datetime.combine(d, time(10, 0), tzinfo=tz(cfg))
    return varied(base, cfg)


def varied(slot: datetime, cfg: dict) -> datetime:
    """Shift a slot by a few minutes (same shift for the same date) so posts don't go out at robotic times."""
    j = int(cfg["week"].get("time_variation_minutes", 0) or 0)
    if j <= 0:
        return slot
    offset = (slot.date().toordinal() * 7919) % (2 * j + 1) - j
    return slot + timedelta(minutes=offset)


def next_slots(cfg: dict, start: datetime, n: int = 5, days: int = 60) -> list[datetime]:
    out: list[datetime] = []
    d = start.date()
    for _ in range(days):
        s = slot_for(d, cfg)
        if s and s >= start:
            out.append(s)
            if len(out) >= n:
                break
        d += timedelta(days=1)
    return out


def slots_between(cfg: dict, start: datetime, end: datetime) -> list[datetime]:
    out, d = [], start.date()
    while d <= end.date():
        s = slot_for(d, cfg)
        if s and start <= s <= end:
            out.append(s)
        d += timedelta(days=1)
    return out


def batch_time(cfg: dict, ref: datetime) -> datetime:
    """The weekly-batch moment ("Sat 18:00") in the same Mon-Sun week as `ref`."""
    spec = str(cfg["week"].get("generate_on") or "Sat 18:00").split()
    day = _norm_day(spec[0]) if spec else "Sat"
    t = parse_hhmm(spec[1] if len(spec) > 1 else "18:00")
    monday = ref.date() - timedelta(days=ref.weekday())
    d = monday + timedelta(days=DAYS.index(day) if day in DAYS else 5)
    return datetime.combine(d, t, tzinfo=ref.tzinfo)


def next_batch_time(cfg: dict, ref: datetime) -> datetime:
    b = batch_time(cfg, ref)
    return b if b > ref else batch_time(cfg, ref + timedelta(days=7))


def iso_week(d: datetime | date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def pretty(dt: datetime) -> str:
    return dt.strftime("%a %d %b, %I:%M %p").replace(" 0", " ")
