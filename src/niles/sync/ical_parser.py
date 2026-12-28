# SPDX-License-Identifier: AGPL-3.0-only
"""Shared iCalendar parsing utilities (RFC 5545).

Used by both CalDAV sync and ICS subscription sync.
"""

import logging
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, field_validator

logger = logging.getLogger(__name__)

ICS_PARTIAL = "ics_partial"
_MAX_DETAILS = 10


class IcsIssue(BaseModel):
    reason: str
    title: str = Field(max_length=100)
    day: date | None

    @field_validator("title", mode="before")
    @classmethod
    def display_title(cls, title: object) -> str:
        if not isinstance(title, str):
            raise ValueError("Invalid calendar title")
        return "Titel ausgeblendet" if "://" in title else title[:100]


class IcsReport(BaseModel):
    imported: int = Field(default=0, ge=0)
    skipped: int = Field(default=0, ge=0)
    detached: int = Field(default=0, ge=0)
    details: list[IcsIssue] = Field(default_factory=list, max_length=_MAX_DETAILS)

    def note(self, reason: str, title: str, start: datetime | None) -> None:
        if len(self.details) < _MAX_DETAILS:
            self.details.append(IcsIssue(reason=reason, title=title, day=start.date() if start else None))


# Regex to parse DTSTART/DTEND lines with optional parameters
_DT_LINE_REGEX = re.compile(r"(DTSTART|DTEND)([^:]*):(.+)")

# Safety cap: max expanded occurrences per recurring event
_MAX_OCCURRENCES = 500

# Windows → IANA timezone mapping (common Exchange/Outlook ICS exports)
_WINDOWS_TZ_MAP: dict[str, str] = {
    "W. Europe Standard Time": "Europe/Berlin",
    "Central European Standard Time": "Europe/Budapest",
    "Central Europe Standard Time": "Europe/Budapest",
    "Romance Standard Time": "Europe/Paris",
    "GMT Standard Time": "Europe/London",
    "Greenwich Standard Time": "Atlantic/Reykjavik",
    "Eastern Standard Time": "America/New_York",
    "Central Standard Time": "America/Chicago",
    "Mountain Standard Time": "America/Denver",
    "Pacific Standard Time": "America/Los_Angeles",
    "AUS Eastern Standard Time": "Australia/Sydney",
    "Tokyo Standard Time": "Asia/Tokyo",
    "China Standard Time": "Asia/Shanghai",
    "India Standard Time": "Asia/Kolkata",
    "FLE Standard Time": "Europe/Helsinki",
    "GTB Standard Time": "Europe/Bucharest",
    "E. Europe Standard Time": "Europe/Chisinau",
    "Russian Standard Time": "Europe/Moscow",
    "Turkey Standard Time": "Europe/Istanbul",
    "Israel Standard Time": "Asia/Jerusalem",
    "Arabic Standard Time": "Asia/Baghdad",
    "Singapore Standard Time": "Asia/Singapore",
    "Korea Standard Time": "Asia/Seoul",
    "New Zealand Standard Time": "Pacific/Auckland",
    "UTC": "UTC",
}


def unfold_ics(text: str) -> str:
    """Unfold iCalendar line continuations (RFC 5545 section 3.1)."""
    return re.sub(r"\r?\n[ \t]", "", text)


def parse_dt(line: str) -> tuple[datetime | None, bool]:
    """Parse a DTSTART or DTEND line. Returns (datetime_utc, is_all_day)."""
    match = _DT_LINE_REGEX.match(line)
    if not match:
        return None, False

    params = match.group(2)
    value = match.group(3).strip()

    # All-day event: VALUE=DATE
    if "VALUE=DATE" in params.upper().split(";"):
        try:
            dt = datetime.strptime(value, "%Y%m%d").replace(tzinfo=timezone.utc)
            return dt, True
        except ValueError:
            return None, False

    # With timezone: TZID=...
    tzid_match = re.search(r"TZID=([^;:]+)", params)
    if tzid_match:
        tz_name = tzid_match.group(1).strip().strip('"')  # Strip quotes
        # Try Windows timezone name mapping first
        iana_name = _WINDOWS_TZ_MAP.get(tz_name, tz_name)
        try:
            tz = ZoneInfo(iana_name)
            dt = datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=tz)
            return dt, False
        except ValueError, KeyError:
            logger.warning("Failed to parse calendar datetime with timezone")
            return None, False

    # UTC (trailing Z)
    if value.endswith("Z"):
        try:
            dt = datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            return dt, False
        except ValueError:
            return None, False

    # Naive datetime (assume UTC)
    try:
        dt = datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
        return dt, False
    except ValueError:
        return None, False


def _parse_exdate_line(line: str) -> list[datetime]:
    """Parse an EXDATE line into datetime values.

    Handles formats: VALUE=DATE, UTC (Z suffix), TZID=..., and comma-separated values.
    """
    colon_idx = line.index(":")
    params = line[:colon_idx]
    values_str = line[colon_idx + 1 :].strip()

    is_date = "VALUE=DATE" in params.upper().split(";")

    tzid = None
    tzid_match = re.search(r"TZID=([^;:]+)", params)
    if tzid_match:
        tz_name = tzid_match.group(1).strip().strip('"')
        iana_name = _WINDOWS_TZ_MAP.get(tz_name, tz_name)
        try:
            tzid = ZoneInfo(iana_name)
        except KeyError, ValueError:
            pass

    results: list[datetime] = []
    for val in values_str.split(","):
        val = val.strip()
        if not val:
            continue
        try:
            if is_date:
                dt = datetime.strptime(val, "%Y%m%d").replace(tzinfo=timezone.utc)
            elif val.endswith("Z"):
                dt = datetime.strptime(val, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            elif tzid:
                dt = datetime.strptime(val, "%Y%m%dT%H%M%S").replace(tzinfo=tzid)
            else:
                dt = datetime.strptime(val, "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
            results.append(dt)
        except ValueError:
            logger.warning("Failed to parse EXDATE value")
    return results


def _extract_value(line: str) -> str:
    """Extract the value from a property line, skipping parameters.

    Handles both ``SUMMARY:text`` and ``SUMMARY;LANGUAGE=de:text``.
    """
    colon_idx = line.find(":")
    if colon_idx < 0:
        return ""
    return line[colon_idx + 1 :].strip()


def _apply_vevent_line(event: dict, line: str) -> None:
    """Apply a single VEVENT property line to the event dict."""
    if line.startswith("SUMMARY"):
        event["summary"] = _extract_value(line)
    elif line.startswith("DESCRIPTION"):
        event["description"] = _extract_value(line)
    elif line.startswith("LOCATION"):
        event["location"] = _extract_value(line)
    elif line.startswith("UID:"):
        event["caldav_uid"] = line[4:].strip()
    elif line.startswith("DTSTART"):
        dt, all_day = parse_dt(line)
        if dt:
            event["dtstart"] = dt
            event["all_day"] = all_day
    elif line.startswith("DTEND"):
        dt, _ = parse_dt(line)
        if dt:
            event["dtend"] = dt
    elif line.startswith("TRANSP"):
        event["transp"] = _extract_value(line)
    elif line.startswith("RRULE:"):
        event["rrule"] = line
    elif line.startswith("EXDATE"):
        try:
            event["exdates"].extend(_parse_exdate_line(line))
        except ValueError, IndexError:
            logger.warning("Failed to parse EXDATE line")


def parse_icalendar(ics_text: str, url: str, *, allow_untitled: bool = False) -> dict | None:
    """Parse iCalendar text into an event dict. Returns None if invalid.

    Extracts the first VEVENT from the given iCalendar text.
    Also extracts RRULE and EXDATE for recurring event expansion.
    """
    unfolded = unfold_ics(ics_text)
    lines = unfolded.split("\n")

    event: dict = {
        "summary": "",
        "dtstart": None,
        "dtend": None,
        "all_day": False,
        "description": "",
        "location": "",
        "transp": "OPAQUE",
        "caldav_uid": "",
        "caldav_url": url,
        "rrule": "",
        "exdates": [],
    }

    in_vevent = False
    for raw_line in lines:
        line = raw_line.strip()

        if line == "BEGIN:VEVENT":
            in_vevent = True
            continue
        if line == "END:VEVENT":
            break
        if in_vevent:
            _apply_vevent_line(event, line)

    if not event["summary"]:
        if not allow_untitled:
            return None
        event["summary"] = "Ohne Titel"

    # Skip events without start time
    if not event["dtstart"]:
        return None

    # Fallback UID from URL
    if not event["caldav_uid"]:
        event["caldav_uid"] = url.rsplit("/", 1)[-1].replace(".ics", "")

    return event


def _strip_recurrence_fields(event: dict) -> dict:
    """Return a copy of *event* without the internal rrule/exdates keys."""
    return {k: v for k, v in event.items() if k not in ("rrule", "exdates")}


def _occurrence_duration(event: dict) -> timedelta:
    """Duration of one occurrence: explicit DTEND, else 1 day (all-day) / 1 hour."""
    dtend = event.get("dtend")
    if dtend:
        return dtend - event["dtstart"]
    return timedelta(days=1) if event["all_day"] else timedelta(hours=1)


def _exdate_lookup(event: dict) -> set:
    """EXDATE set for exclusion: by date for all-day, by UTC datetime otherwise."""
    exdates = event.get("exdates", [])
    if event["all_day"]:
        return {d.date() for d in exdates}
    return {d.astimezone(timezone.utc).replace(microsecond=0) for d in exdates}


def _parse_rrule(rrule_str: str, dtstart: datetime) -> Any:
    """Parse an RRULE string to a dateutil rule, or None on failure/missing dep."""
    try:
        from dateutil.rrule import rrulestr
    except ImportError:
        logger.warning("python-dateutil not installed, skipping RRULE expansion")
        return None
    rule_value = rrule_str[6:] if rrule_str.upper().startswith("RRULE:") else rrule_str
    try:
        return rrulestr(rule_value, dtstart=dtstart)
    except ValueError, TypeError:
        logger.warning("Failed to parse calendar recurrence rule")
        return None


def _occurrence_uid(uid: str, start: datetime, all_day: bool) -> str:
    return uid + "@" + start.strftime("%Y%m%d" if all_day else "%Y%m%dT%H%M%S")


def _build_occurrence(event: dict, occ_start: datetime, duration: timedelta, original_uid: str) -> dict:
    """Build a single expanded occurrence dict with a unique caldav_uid."""
    return {
        "summary": event["summary"],
        "dtstart": occ_start,
        "dtend": occ_start + duration,
        "all_day": event["all_day"],
        "description": event["description"],
        "location": event["location"],
        "transp": event.get("transp", "OPAQUE"),
        "caldav_uid": _occurrence_uid(original_uid, occ_start, event["all_day"]),
        "caldav_url": event["caldav_url"],
    }


def expand_recurring_event(
    event: dict,
    window_start: datetime,
    window_end: datetime,
    *,
    strict: bool = False,
) -> list[dict]:
    """Expand a recurring event into individual occurrences within the window.

    If the event has no RRULE, returns [event] unchanged (without rrule/exdates keys).
    Otherwise returns a list of expanded occurrence dicts with unique caldav_uids.
    Each occurrence uid is formatted as "{original_uid}@{date_or_datetime}".
    """
    rrule_str = event.get("rrule", "")
    if not rrule_str:
        return [_strip_recurrence_fields(event)]

    rule = _parse_rrule(rrule_str, event["dtstart"])
    if rule is None:
        if strict:
            raise _SeriesError("Invalid calendar recurrence")
        return [_strip_recurrence_fields(event)]

    duration = _occurrence_duration(event)
    exdate_set = _exdate_lookup(event)
    original_uid = event["caldav_uid"]
    results: list[dict] = []

    for occ_start in rule.xafter(window_start, inc=True):
        if occ_start > window_end:
            break

        # EXDATE exclusion: compare by date for all-day, by UTC datetime otherwise
        key = occ_start.date() if event["all_day"] else occ_start.astimezone(timezone.utc).replace(microsecond=0)
        if key in exdate_set:
            continue
        if len(results) >= _MAX_OCCURRENCES:
            if strict:
                raise _SeriesError("Calendar recurrence exceeds the occurrence limit")
            logger.warning("Capped RRULE expansion at %d", _MAX_OCCURRENCES)
            break

        results.append(_build_occurrence(event, occ_start, duration, original_uid))

    return results


def _split_vevents(ics_text: str) -> list[str]:
    lines = unfold_ics(ics_text).strip().splitlines()
    if not lines or lines[0] != "BEGIN:VCALENDAR" or lines[-1] != "END:VCALENDAR":
        raise ValueError("Incomplete calendar")
    stack: list[str] = []
    blocks = []
    for i, line in enumerate(lines):
        if not line:
            continue
        if ":" not in line or (not stack and i != 0):
            raise ValueError("Malformed calendar")
        if line.startswith("BEGIN:"):
            if line == "BEGIN:VEVENT":
                if stack != ["VCALENDAR"]:
                    raise ValueError("Invalid calendar event")
                first = i
            stack.append(line[6:])
        elif line.startswith("END:"):
            if not stack or stack.pop() != line[4:]:
                raise ValueError("Unbalanced calendar components")
            if line == "END:VEVENT":
                blocks.append("BEGIN:VCALENDAR\n" + "\n".join(lines[first : i + 1]) + "\nEND:VCALENDAR")
    if stack:
        raise ValueError("Truncated calendar")
    return blocks


def calendar_events(
    text: str, url: str, start: datetime, end: datetime, prefix: str = "", *, report: IcsReport | None = None
) -> list[dict]:
    """Keep CalDAV strict. ICS callers collecting errors must not reconcile deletions."""
    groups: dict[str, list[str]] = {}
    for block in _split_vevents(text):
        uid = re.search(r"^UID:(.+)$", block, re.MULTILINE)
        groups.setdefault(uid[1].strip() if uid else "", []).append(block)

    events = []
    for key, blocks in groups.items():
        try:
            if not key:
                raise _SeriesError("Missing calendar UID")
            events.extend(_series_events(blocks, prefix + key, url, start, end, report))
        except (ValueError, OverflowError) as exc:
            if report is None:
                raise
            report.skipped += 1
            lines = blocks[0].splitlines()
            title = next((_extract_value(line) for line in lines if line.startswith("SUMMARY")), "")
            dt = next((parse_dt(line)[0] for line in lines if line.startswith("DTSTART")), None)
            report.note(str(exc) if isinstance(exc, _SeriesError) else "Invalid calendar recurrence", title, dt)
    if report is not None:
        report.imported = len(events)
    return events


class _SeriesError(ValueError):
    """A fixed reason without feed contents, safe for the owner's sync report."""


def _series_events(
    blocks: list[str], key: str, url: str, start: datetime, end: datetime, report: IcsReport | None
) -> list[dict]:
    """An invalid override must not cause the original occurrence to reappear."""
    master = None
    exceptions = []
    overrides = []
    for block in blocks:
        recurrence = re.search(r"^RECURRENCE-ID([;:].*)$", block, re.MULTILINE)
        cancelled = "STATUS:CANCELLED" in block.upper().splitlines()
        if recurrence:
            original, original_all_day = parse_dt("DTSTART" + recurrence[1])
            if original is None or "RANGE=" in recurrence[1]:
                raise _SeriesError("Unsupported recurrence exception")
            exceptions.append(original)
        if cancelled:
            continue
        event = parse_icalendar(block, url, allow_untitled=report is not None)
        if not event:
            raise _SeriesError("Invalid calendar event")
        if any(line.startswith("RDATE") for line in block.splitlines()):
            raise _SeriesError("Unsupported calendar recurrence dates")
        if any(line.startswith("DTEND") for line in block.splitlines()) and event["dtend"] is None:
            raise _SeriesError("Invalid calendar end date")
        event["caldav_uid"] = key
        if recurrence:
            overrides.append((exceptions[-1], original_all_day, event))
        elif master is not None:
            raise _SeriesError("Duplicate calendar UID")
        else:
            master = event
    if exceptions and master is None and report is not None and len(exceptions) == len(blocks) and overrides:
        if any(event["rrule"] for _, _, event in overrides) or len(set(exceptions)) != len(exceptions):
            raise _SeriesError("Unsupported recurrence exception")
        for original, all_day, event in overrides:
            event["caldav_uid"] = _occurrence_uid(key, original, all_day)
            report.note("Detached occurrence", event["summary"], event["dtstart"])
        report.detached += len(overrides)
        return [_strip_recurrence_fields(event) for _, _, event in overrides]
    if exceptions and (master is None or not master["rrule"]):
        raise _SeriesError("Missing recurrence master")
    if master is None:
        return []
    master["exdates"].extend(exceptions)
    events = expand_recurring_event(master, start, end, strict=True)
    for original, _, event in overrides:
        local = original.astimezone(master["dtstart"].tzinfo)
        event["caldav_uid"] = _occurrence_uid(key, local, master["all_day"])
        events.append(event)
    return events
