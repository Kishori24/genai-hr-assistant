"""Deterministic leave planning. No messages or employee data go to an LLM."""

import re
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def extract_allowance(content: str) -> int | None:
    """Only a complete, unconditional statement can be proposed as a rule."""
    match = re.fullmatch(
        r"Employees receive ([0-9]{1,3}) (?:paid|earned) (?:leave days|leaves|days of leave) annually\.?",
        " ".join(content.split()),
        re.IGNORECASE,
    )
    if match and int(match[1]) <= 366:
        return int(match[1])
    return None


class PolicyInput(StrictInput):
    expected_working_days: list[int] | None = Field(default=None, max_length=7)
    source_version: int | None = Field(default=None, strict=True, ge=1)
    year: int = Field(strict=True, ge=2000, le=9998)
    allowance: int = Field(strict=True, ge=0, le=366)
    holidays: list[date] = Field(max_length=366)
    expected_revision: int = Field(strict=True, ge=0)


class Dates(StrictInput):
    kind: Literal["paid", "unpaid"]
    start_date: date
    end_date: date


class Preview(StrictInput):
    prompt: str = Field(min_length=1, max_length=240)


class Submission(Dates):
    token: str = Field(pattern=r"^[a-f0-9]{64}$")
    request_id: str = Field(pattern=r"^[a-f0-9]{32}$")


WEEK = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def parse_prompt(prompt: str, today: date) -> Dates:
    text = " ".join(prompt.lower().strip(".!? ").split())
    match = re.fullmatch(
        r"(?:(?:i need|i want|request|take|apply for|i need to take) )?"
        r"(?:(paid|unpaid) )?leave (?:on |from )?(.+)",
        text,
    )
    if not match:
        raise ValueError("Try ‘I need leave next Monday and Tuesday’ or select dates.")
    kind, period = match.groups()
    dates = re.fullmatch(
        r"(\d{4}-\d\d-\d\d)(?: (?:to|through) (\d{4}-\d\d-\d\d))?", period
    )
    if dates:
        start = date.fromisoformat(dates[1])
        end = date.fromisoformat(dates[2]) if dates[2] else start
    elif period in ("today", "tomorrow"):
        start = end = today + timedelta(days=int(period == "tomorrow"))
    else:
        days = re.fullmatch(r"next ([a-z]+)(?: (and|to|through) ([a-z]+))?", period)
        if not days or days[1] not in WEEK or (days[3] and days[3] not in WEEK):
            raise ValueError(
                "Specify the dates, for example ‘leave next Monday to Wednesday’."
            )
        first = WEEK.index(days[1])
        start = today + timedelta(days=(first - today.weekday()) % 7 or 7)
        span = (WEEK.index(days[3]) - first) % 7 if days[3] else 0
        if days[2] == "and" and span != 1:
            raise ValueError(
                "For nonconsecutive days, preview each request separately."
            )
        end = start + timedelta(days=span)
    return Dates(kind=kind or "paid", start_date=start, end_date=end)


def business_days(
    start: date, end: date, holidays: list[str], working_days=range(5)
) -> int:
    excluded = set(holidays)
    return sum(
        day.weekday() in working_days and day.isoformat() not in excluded
        for day in (start + timedelta(days=i) for i in range((end - start).days + 1))
    )
