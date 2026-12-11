"""Conservative Korean date/time interpretation for single timed candidates."""

from datetime import date, datetime, time, timedelta
import re
from zoneinfo import ZoneInfo


SINO_DIGITS = "일이삼사오육칠팔구"
SINO_SHORT = rf"(?:[{SINO_DIGITS}]?\s*십\s*[{SINO_DIGITS}]?|[{SINO_DIGITS}])"
SINO_YEAR = rf"[{SINO_DIGITS}]\s*천\s*(?:[{SINO_DIGITS}]\s*백\s*)?(?:[{SINO_DIGITS}]?\s*십\s*)?[{SINO_DIGITS}]?"
CALENDAR_DATE = (
    rf"(?:(?P<year>[0-9]{{4}}|{SINO_YEAR})\s*년\s*)?"
    rf"(?P<month>[0-9]{{1,2}}|{SINO_SHORT})\s*월\s*(?P<day>[0-9]{{1,2}}|{SINO_SHORT})\s*일"
)
DATE_PHRASES = re.compile(
    rf"{CALENDAR_DATE}|[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}|(?<![0-9])(?P<short_day>[0-9]{{1,2}}일)"
    r"|(?:이번|다음|지난)\s*(?:주|달)(?:\s*[월화수목금토일]요일)?(?:쯤)?"
    r"|(?:어제|오늘|내일|모레|글피)(?:쯤)?|[월화수목금토일]요일"
)
KOREAN_HOURS = dict(zip("한 두 세 네 다섯 여섯 일곱 여덟 아홉 열 열한 열두".split(), range(1, 13)))
HOUR = rf"(?:[0-9]{{1,2}}|{'|'.join(KOREAN_HOURS)})"
PERIOD = r"오전|오후|아침|새벽|저녁|밤"
MINUTES = r"반|[0-9]{1,2}분"
CLOCK = rf"(?:(?:{PERIOD})\s*)?(?:[0-9]{{1,2}}:[0-9]{{2}}|{HOUR}\s*시\s*(?:{MINUTES})?)"
CLOCK_PARTS = re.compile(
    rf"(?:({PERIOD})\s*)?(?:([0-9]{{1,2}}):([0-9]{{2}})|({HOUR})\s*시\s*({MINUTES})?)"
)
CLOCK_RANGE = re.compile(
    rf"({CLOCK})\s*(?:부터|[~～\-–])\s*"
    rf"(?:(다음\s*날|익일|(?:[0-9]{{4}}년\s*)?[0-9]{{1,2}}월\s*[0-9]{{1,2}}일)\s*)?"
    rf"({CLOCK})\s*(?:까지|로)?"
)
DAY_REPLACEMENT = re.compile(
    r"(?<![0-9])([0-9]{1,2})일\s*대신\s*([0-9]{1,2}일)([^.!?]*?)"
    r"(?:변경(?:합니다|하겠습니다|하죠|했습니다)|바꾸(?:겠습니다|죠))(?=[\s.!?]|$)"
)
RELATIVE_DAYS = {"어제": -1, "오늘": 0, "내일": 1, "모레": 2}
WEEKDAYS = "월화수목금토일"
WEEKDAY = rf"[{WEEKDAYS}]요일"
EXPLICIT_DATE = re.compile(rf"{CALENDAR_DATE}(?:\s*(?P<weekday>[{WEEKDAYS}])요일)?")
UNSUPPORTED = re.compile(r"종일|매일|매주|매월|매년|격주|반복")


def date_choices(segments):
    matches = [match for segment in segments for match in DATE_PHRASES.finditer(segment.text)]
    if any(match["short_day"] for match in matches) and any(match["month"] for match in matches):
        return list(dict.fromkeys(match[0] for match in matches))
    return []


def calendar_number(raw):
    if raw.isascii():
        return int(raw)
    total, digit = 0, 0
    for character in "".join(raw.split()):
        if character in SINO_DIGITS:
            digit = SINO_DIGITS.index(character) + 1
        else:
            total += (digit or 1) * {"십": 10, "백": 100, "천": 1000}[character]
            digit = 0
    return total + digit


def literal_calendar_date(raw, local_date, evidence):
    """Recover an equivalent explicit date from the item's own citations."""
    if not EXPLICIT_DATE.fullmatch(raw):
        return None
    day = resolve_date(raw, local_date, ())
    if day is None:
        return None
    matches = {
        match[0] for text in evidence for match in EXPLICIT_DATE.finditer(text)
        if resolve_date(match[0], local_date, ()) == day
    }
    return next(iter(matches)) if len(matches) == 1 else None


def resolve_date(raw, local_date, evidence):
    if not raw:
        return None
    try:
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw):
            return date.fromisoformat(raw)
        if raw in RELATIVE_DAYS:
            return local_date + timedelta(days=RELATIVE_DAYS[raw]) if local_date else None
        if re.fullmatch(WEEKDAY, raw):
            dates = {
                resolve_date(match[0], local_date, ())
                for text in evidence for match in EXPLICIT_DATE.finditer(text)
                if match["weekday"] == raw[0]
            }
            return next(iter(dates)) if len(dates) == 1 else None
        match = re.fullmatch(r"(이번|다음)\s*주\s*([월화수목금토일])요일", raw)
        if match and local_date:
            week = 7 if match[1] == "다음" else 0
            return local_date + timedelta(days=week + WEEKDAYS.index(match[2]) - local_date.weekday())
        match = EXPLICIT_DATE.fullmatch(raw)
        if match:
            year = calendar_number(match["year"]) if match["year"] else None
            if year is None and local_date:
                year = local_date.year
            if year is None:
                return None
            day = date(year, calendar_number(match["month"]), calendar_number(match["day"]))
            weekday = match["weekday"]
            return day if weekday is None or day.weekday() == WEEKDAYS.index(weekday) else None
        match = re.fullmatch(r"([0-9]{1,2})일", raw)
        if match:
            months = {
                (calendar_number(d["year"]), calendar_number(d["month"]))
                for text in evidence for d in re.finditer(CALENDAR_DATE, text) if d["year"]
            }
            if len(months) == 1:
                year, month = months.pop()
                return date(year, month, int(match[1]))
    except (ValueError, OverflowError):
        return None
    return None


def resolve_time(raw, period=None):
    match = CLOCK_PARTS.fullmatch(raw.strip())
    if match is None:
        return None, None
    marker, digital_hour, digits, spoken_hour, minutes = match.groups()
    hour_text = digital_hour or spoken_hour
    hour = KOREAN_HOURS[hour_text] if hour_text in KOREAN_HOURS else int(hour_text)
    minute = int(digits) if digits else 30 if minutes == "반" else int(minutes[:-1]) if minutes else 0
    if marker:
        period = "am" if marker in {"오전", "아침", "새벽"} else "pm"
        if not 1 <= hour <= 12 or (marker == "밤" and hour == 12):
            return None, None
    if period is not None and 1 <= hour <= 12:
        hour = hour % 12 + (12 if period == "pm" else 0)
    elif not marker and hour < 13 and hour != 0 and digits is None:
        # Bare Korean hours such as "3시" need an AM/PM cue.
        return None, None
    try:
        return time(hour, minute), period
    except ValueError:
        return None, None


def local_datetime(day, clock, zone):
    if not (day and clock and zone):
        return None
    naive = datetime.combine(day, clock)
    before = naive.replace(tzinfo=zone, fold=0)
    after = naive.replace(tzinfo=zone, fold=1)
    # A transition can make a wall time ambiguous or nonexistent.
    return before if before.utcoffset() == after.utcoffset() else None


def revised_event(event, local_date, evidence):
    """Find a single cited day replacement grounded in an earlier date."""
    if event.status == "cancelled" or not event.date_text:
        return event, False
    selected = resolve_date(event.date_text, local_date, evidence)
    if selected is None:
        return event, False
    earlier_dates = set()
    changes = []
    for text in evidence:
        for match in DAY_REPLACEMENT.finditer(text):
            old = resolve_date(f"{match[1]}일", local_date, evidence)
            new = resolve_date(match[2], local_date, evidence)
            if old in earlier_dates and new is not None and old != new and selected in (old, new):
                changes.append((match, new))
        for phrase in DATE_PHRASES.finditer(text):
            day = resolve_date(phrase[0], local_date, evidence)
            if day is not None:
                earlier_dates.add(day)
    if len(changes) != 1:
        return event, False
    change, new = changes[0]
    if selected == new:
        return event, True
    phrase = change[3].strip()
    clock = CLOCK_RANGE.fullmatch(phrase) or re.fullmatch(CLOCK, phrase.removesuffix("로").rstrip())
    return event.model_copy(update={"date_text": change[2], "time_text": clock[0] if clock else None}), True


def event_times(event, zone, local_date, evidence):
    raw = event.time_text
    if not raw or any(UNSUPPORTED.search(text) for text in evidence):
        return None, None
    date_text = event.date_text
    if date_text and date_text.endswith(" " + raw):
        date_text = date_text.removesuffix(raw).rstrip()
    start_day = resolve_date(date_text, local_date, evidence)
    weekday_clock = re.fullmatch(rf"({WEEKDAY})\s+(.+)", raw)
    if weekday_clock:
        if not start_day or start_day.weekday() != WEEKDAYS.index(weekday_clock[1][0]):
            return None, None
        raw = weekday_clock[2]
    match = CLOCK_RANGE.fullmatch(raw)
    if not match:
        start, _ = resolve_time(raw)
        return local_datetime(start_day, start, zone), None
    start, period = resolve_time(match[1])
    end, _ = resolve_time(match[3], period)
    end_day = start_day
    if match[2]:
        if match[2].replace(" ", "") in {"다음날", "익일"}:
            end_day = None if start_day is None or start_day == date.max else start_day + timedelta(days=1)
        else:
            end_day = resolve_date(match[2], local_date, evidence)
    start_at = local_datetime(start_day, start, zone)
    end_at = local_datetime(end_day, end, zone)
    if start_at and end_at and end_at > start_at:
        return start_at, end_at
    return start_at, None


def task_deadline(raw, zone, local_date, evidence):
    if not raw:
        return None
    match = re.fullmatch(rf"(.+?)\s+({CLOCK})\s*(?:까지)?", raw)
    if match is None:
        day = raw.removesuffix("까지").rstrip()
        return resolve_date(day, local_date, evidence) if zone else None
    clock, _ = resolve_time(match[2])
    return local_datetime(resolve_date(match[1], local_date, evidence), clock, zone)


def unambiguous_date_deadline(acceptance, zone, local_date, evidence):
    # Recover only a date the assignee explicitly repeated as a deadline.
    if not re.search(r"(?:제가|내가)\s[^.!?]*(?:보내|전달하|제출하|공유하|발송하|드리|확인하|마치)겠습니다",
                     acceptance):
        return None
    matches = {
        match[0]
        for text in evidence
        for match in DATE_PHRASES.finditer(text)
        if task_deadline(match[0], zone, local_date, evidence) is not None
    }
    if len(matches) != 1:
        return None
    day, = matches
    literal = re.search(re.escape(day) + r"\s*까지", acceptance)
    return literal[0] if literal else None


def earlier_deadline_anchor(raw, offer, correction, earlier, local_date):
    """Find the dated mention of an explicitly shifted one-hour deadline."""
    if not raw or not re.search(r"한\s*시간(?:만)?\s*당겨", correction):
        return None
    selected = re.fullmatch(rf"({WEEKDAY})\s+({CLOCK})\s*(?:까지)?", raw)
    if selected is None:
        return None
    clock, period = resolve_time(selected[2])
    if clock is None or clock.hour == 23:
        return None
    previous_clock = clock.replace(hour=clock.hour + 1)
    weekday = selected[1]
    old = re.search(rf"{weekday}\s+({CLOCK})", offer)
    if old is None or resolve_time(old[1], period)[0] != previous_clock:
        return None
    anchors = []
    for segment in earlier:
        for match in EXPLICIT_DATE.finditer(segment.text):
            if match["weekday"] != weekday[0] or not resolve_date(match[0], local_date, ()):
                continue
            time_after = re.match(rf"[\s?,.]*({CLOCK})", segment.text[match.end():])
            if time_after and resolve_time(time_after[1])[0] == previous_clock:
                anchors.append(segment.segment_id)
    return anchors[0] if len(anchors) == 1 else None


def call_clock(transcript):
    zone = ZoneInfo(transcript.timezone) if transcript.timezone else None
    local_date = transcript.call_started_at.astimezone(zone).date() if zone and transcript.call_started_at else None
    return zone, local_date
