"""從文字抽一筆行事曆。一則訊息最多一筆。"""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

TAIPEI = ZoneInfo("Asia/Taipei")

_ISO_RE = re.compile(r"(?<!\d)(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?!\d)")
_YMD_RE = re.compile(r"(?<!\d)(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*[日號]")
_MD_RE = re.compile(r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*[日號]")
_REL_RE = re.compile(r"大後天|後天|明天|今天")
_WEEK_RE = re.compile(
    r"(下週|下周|下星期|下禮拜|本週|本周|本星期|這週|這周|這星期|週|周|星期|禮拜)"
    r"([一二三四五六日天])"
)
_TIME_RE = re.compile(
    r"(上午|下午|晚上|中午|凌晨)?"
    r"\s*"
    r"(\d{1,2}|[零〇一二兩三四五六七八九十]{1,3})"
    r"\s*"
    r"(?:[:：](\d{1,2})|點(?:\s*半|\s*(\d{1,2})\s*分)?)"
)
_REL_DAYS = {"今天": 0, "明天": 1, "後天": 2, "大後天": 3}
_WEEKDAY = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
_NEXT_WEEK = {"下週", "下周", "下星期", "下禮拜"}
_THIS_WEEK = {"本週", "本周", "本星期", "這週", "這周", "這星期"}
_HINTS = ("開會", "會議", "截止", "交件", "交付", "安排", "提醒", "到場", "開始")
_CN = {"零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


class _TimeHit:
    def __init__(self, start: int, hour: int, minute: int, explicit: bool):
        self.start = start
        self.hour = hour
        self.minute = minute
        self.explicit = explicit


def now_iso() -> str:
    return datetime.now(TAIPEI).isoformat(timespec="seconds")


def parse_received(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=TAIPEI)
    return parsed.astimezone(TAIPEI)


def _parse_small_int(token: str) -> int | None:
    if token.isdigit():
        return int(token)
    if token == "十":
        return 10
    if len(token) == 2 and token[0] == "十" and token[1] in _CN:
        return 10 + _CN[token[1]]
    if len(token) == 2 and token[1] == "十" and token[0] in _CN:
        return _CN[token[0]] * 10
    if len(token) == 3 and token[1] == "十" and token[0] in _CN and token[2] in _CN:
        return _CN[token[0]] * 10 + _CN[token[2]]
    if len(token) == 1 and token in _CN:
        return _CN[token]
    return None


def _apply_meridiem(hour: int, meridiem: str | None) -> int | None:
    if hour < 0 or hour > 23:
        return None
    if meridiem is None:
        return hour
    if meridiem in ("上午", "凌晨"):
        if hour == 12:
            return 0
        if 0 <= hour <= 11:
            return hour
        return None
    if meridiem in ("下午", "晚上"):
        if hour == 12:
            return 12
        if 1 <= hour <= 11:
            return hour + 12
        if 13 <= hour <= 23:
            return hour
        return None
    if meridiem == "中午":
        if hour == 12:
            return 12
        if 1 <= hour <= 11:
            return hour + 12
        return None
    return None


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _week_date(today: date, prefix: str, day_token: str) -> date:
    weekday = _WEEKDAY[day_token]
    monday = today - timedelta(days=today.weekday())
    if prefix in _NEXT_WEEK:
        return monday + timedelta(days=7 + weekday)
    if prefix in _THIS_WEEK:
        return monday + timedelta(days=weekday)
    delta = (weekday - today.weekday()) % 7
    return today + timedelta(days=delta)


def _first_date(text: str, received: datetime) -> date | None:
    found: list[tuple[int, date]] = []
    for match in _ISO_RE.finditer(text):
        parsed = _safe_date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        if parsed:
            found.append((match.start(), parsed))
    for match in _YMD_RE.finditer(text):
        parsed = _safe_date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        if parsed:
            found.append((match.start(), parsed))
    for match in _MD_RE.finditer(text):
        month, day = int(match.group(1)), int(match.group(2))
        parsed = _safe_date(received.year, month, day)
        if parsed and parsed < received.date() - timedelta(days=1):
            parsed = _safe_date(received.year + 1, month, day)
        if parsed:
            found.append((match.start(), parsed))
    for match in _REL_RE.finditer(text):
        found.append((match.start(), received.date() + timedelta(days=_REL_DAYS[match.group(0)])))
    for match in _WEEK_RE.finditer(text):
        found.append((match.start(), _week_date(received.date(), match.group(1), match.group(2))))
    if not found:
        return None
    found.sort(key=lambda item: item[0])
    return found[0][1]


def _iter_times(text: str) -> list[_TimeHit]:
    hits: list[_TimeHit] = []
    for match in _TIME_RE.finditer(text):
        hour = _parse_small_int(match.group(2))
        if hour is None:
            continue
        colon_minute = match.group(3)
        fen_minute = match.group(4)
        raw = match.group(0)
        if colon_minute is not None:
            minute = int(colon_minute)
        elif "半" in raw:
            minute = 30
        elif fen_minute is not None:
            minute = int(fen_minute)
        else:
            minute = 0
        adjusted = _apply_meridiem(hour, match.group(1))
        if adjusted is None or not 0 <= minute <= 59:
            continue
        explicit = match.group(1) is not None or colon_minute is not None
        hits.append(_TimeHit(match.start(), adjusted, minute, explicit))
    return hits


def _pick_time(text: str) -> _TimeHit | None:
    hits = _iter_times(text)
    explicit = [hit for hit in hits if hit.explicit]
    if explicit:
        return min(explicit, key=lambda hit: hit.start)
    if not any(hint in text for hint in _HINTS):
        return None
    if not hits:
        return None
    return min(hits, key=lambda hit: hit.start)


def _event_title(text: str) -> str:
    if "開會" in text or "會議" in text:
        return "會議"
    if "截止" in text:
        return "截止"
    if "交件" in text or "交付" in text:
        return "交件"
    compact = re.sub(r"\s+", " ", text).strip()
    return compact[:30] or "行程"


def _event_id(message_id: str, start: str) -> str:
    digest = hashlib.sha256(f"{message_id}|{start}".encode("utf-8")).hexdigest()[:16]
    return f"evt_{digest}"


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def extract_event(text: str, received: datetime, message_id: str) -> dict | None:
    found_date = _first_date(text, received)
    found_time = _pick_time(text)
    if found_date is None and found_time is None:
        return None
    if found_time is None:
        start = datetime(found_date.year, found_date.month, found_date.day, tzinfo=TAIPEI)
        end: datetime | None = None
        all_day = True
    elif found_date is None:
        start = datetime(
            received.year,
            received.month,
            received.day,
            found_time.hour,
            found_time.minute,
            tzinfo=TAIPEI,
        )
        if start <= received:
            start += timedelta(days=1)
        end = start + timedelta(hours=1)
        all_day = False
    else:
        start = datetime(
            found_date.year,
            found_date.month,
            found_date.day,
            found_time.hour,
            found_time.minute,
            tzinfo=TAIPEI,
        )
        end = start + timedelta(hours=1)
        all_day = False
    start_text = _iso(start)
    return {
        "event_id": _event_id(message_id, start_text),
        "title": _event_title(text),
        "start": start_text,
        "end": None if end is None else _iso(end),
        "all_day": all_day,
        "timezone": "Asia/Taipei",
        "description": text,
        "source_message_id": message_id,
    }
