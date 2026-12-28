"""Read a trip file (YAML) and check that it is complete."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

import yaml

MEALS = ("breakfast", "lunch", "dinner")
COST_KINDS = ("lodging", "transport", "other")


class TripError(ValueError):
    pass


class _Loader(yaml.BaseLoader):
    """Keeps every value as text, so 1.250 or 12:30 is never turned into another number."""

    def construct_mapping(self, node, deep=False):
        keys = [self.construct_object(k, deep=True) for k, _ in node.value]
        twice = {str(k) for k in keys if keys.count(k) > 1}
        if twice:
            raise TripError(f"line {node.start_mark.line + 1}: {', '.join(sorted(twice))} appears twice")
        return super().construct_mapping(node, deep)


@dataclass(frozen=True)
class Stop:
    place: str
    country: str
    city: str | None
    at: datetime
    timed: bool  # False when the file gives no arrival time
    unlisted: bool = False


@dataclass(frozen=True)
class Break:
    first: date
    last: date

    @property
    def days(self) -> int:
        return (self.last - self.first).days + 1


@dataclass(frozen=True)
class Cost:
    kind: str
    title: str  # e.g. "Flugticket"
    label: str
    amount: Decimal
    original: str = ""
    on: date | None = None
    file: Path | None = None


@dataclass(frozen=True)
class Trip:
    path: Path
    title: str
    traveler: str
    project: str
    purpose: str
    stops: tuple[Stop, ...]  # first is the start, last is the end
    breaks: tuple[Break, ...] = ()
    meals: dict[date, tuple[str, ...]] = field(default_factory=dict)
    costs: tuple[Cost, ...] = ()
    paid: Decimal = Decimal(0)
    rates_year: int | None = None
    continues_before: bool = False  # already away the night before the first day
    continues_after: bool = False  # still away the night after the last day
    overnight: bool = True  # False: out past midnight without sleeping away
    skip_days: tuple[date, ...] = ()  # claimed in another trip

    @property
    def start(self) -> datetime:
        return self.stops[0].at

    @property
    def end(self) -> datetime:
        return self.stops[-1].at

    @property
    def first_day(self) -> date:
        return self.start.date()

    @property
    def last_day(self) -> date:
        # An end at 00:00 is the end of the day before.
        if self.end.time() == time(0) and self.end > self.start:
            return self.end.date() - timedelta(days=1)
        return self.end.date()


TOP_KEYS = {
    "title", "traveler", "project", "purpose", "stops", "breaks", "meals", "costs", "paid",
    "rates_year", "continues_before", "continues_after", "overnight", "skip_days",
}
STOP_KEYS = {"place", "country", "city", "at", "unlisted"}
COST_KEYS = {"kind", "title", "label", "amount", "original", "date", "file"}


def _only(data: dict, allowed: set[str], where: str) -> None:
    if not isinstance(data, dict):
        raise TripError(f"{where}: expected 'key: value' pairs, got {data!r}")
    unknown = set(map(str, data)) - allowed
    if unknown:
        raise TripError(f"{where}: unknown field {', '.join(sorted(unknown))}. Known: {', '.join(sorted(allowed))}")


def _need(data: dict, key: str, where: str) -> str:
    value = data.get(key)
    if value is None or not str(value).strip():
        raise TripError(f"{where}: '{key}' is missing")
    return str(value).strip()


def _datetime(value: object, where: str) -> datetime:
    try:
        return datetime.strptime(str(value).strip(), "%Y-%m-%d %H:%M")
    except ValueError:
        raise TripError(f"{where}: '{value}' is not a time like 2026-03-01 08:30") from None


def _date(value: object, where: str) -> date:
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        raise TripError(f"{where}: '{value}' is not a date like 2026-03-01") from None


def _money(value: object, where: str) -> Decimal:
    if not re.fullmatch(r"\d+(\.\d{1,2})?", str(value)):
        raise TripError(f"{where}: '{value}' is not an amount like 1374.49 (point for cents, nothing for thousands)")
    return Decimal(str(value))


def _flag(data: dict, key: str, where: str) -> bool:
    value = data.get(key, "false")
    if value not in ("true", "false"):
        raise TripError(f"{where}: '{key}' must be true or false")
    return value == "true"


def load(path: Path) -> Trip:
    path = Path(path)
    try:
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=_Loader)
    except TripError as e:
        raise TripError(f"{path.name}, {e}") from None
    except yaml.YAMLError as e:
        raise TripError(f"{path.name}: not valid YAML: {e}") from None
    return parse(data, path)


def parse(data: dict, path: Path) -> Trip:
    name = path.name
    _only(data, TOP_KEYS, name)

    raw_stops = data.get("stops") or []
    if not isinstance(raw_stops, list) or len(raw_stops) < 3:
        raise TripError(f"{name}: 'stops' needs a start, at least one destination, and an end")
    stops: list[Stop] = []
    for i, raw in enumerate(raw_stops):
        where = f"{name}, stop {i + 1}"
        _only(raw, STOP_KEYS, where)
        timed = bool(raw.get("at"))
        if not timed and (i in (0, len(raw_stops) - 1) or len(raw_stops) > 3):
            raise TripError(f"{where}: 'at' is missing. Only a single destination may leave it out.")
        at = _datetime(raw["at"], where) if timed else stops[-1].at
        # Flying east over the date line lands earlier by the clock. checks.py mentions it.
        if stops and at < stops[-1].at and (at.date() < stops[-1].at.date() or raw["country"] == stops[-1].country):
            raise TripError(f"{where}: {at:%Y-%m-%d %H:%M} is before the stop above it")
        stops.append(
            Stop(
                place=_need(raw, "place", where),
                country=_need(raw, "country", where),
                city=str(raw["city"]).strip() if raw.get("city") else None,
                at=at,
                timed=timed,
                unlisted=_flag(raw, "unlisted", where),
            )
        )
    if stops[-1].at <= stops[0].at:
        raise TripError(f"{name}: the trip ends before it starts")

    trip = Trip(
        path=path,
        title=_need(data, "title", name),
        traveler=_need(data, "traveler", name),
        project=str(data.get("project") or "").strip(),
        purpose=str(data.get("purpose") or "").strip(),
        stops=tuple(stops),
        breaks=tuple(_break(b, name) for b in data.get("breaks") or []),
        meals=_meals(data.get("meals") or {}, name),
        costs=tuple(_cost(c, path, i) for i, c in enumerate(data.get("costs") or [], 1)),
        paid=_money(data.get("paid", 0), f"{name}, paid"),
        rates_year=_year(data.get("rates_year"), name),
        continues_before=_flag(data, "continues_before", name),
        continues_after=_flag(data, "continues_after", name),
        overnight=_flag(data, "overnight", name) if "overnight" in data else True,
        skip_days=tuple(_date(d, f"{name}, skip_days") for d in data.get("skip_days") or []),
    )
    two_dates = (trip.last_day - trip.first_day).days == 1
    if "overnight" in data and not trip.overnight and not two_dates:
        raise TripError(f"{name}: 'overnight: false' is only for a trip that runs past one midnight")
    if two_dates and "overnight" not in data and trip.end - trip.start < timedelta(hours=24):
        raise TripError(
            f"{name}: the trip runs past midnight but is shorter than 24 hours. "
            "Add 'overnight: true' if the traveller slept away, otherwise 'overnight: false'."
        )
    _check_dates(trip, name)
    return trip


def _year(value: object, name: str) -> int | None:
    if value is None:
        return None
    if not re.fullmatch(r"20\d\d", str(value)):
        raise TripError(f"{name}: 'rates_year' must be a year like 2026")
    return int(str(value))


def _break(raw: dict, name: str) -> Break:
    where = f"{name}, breaks"
    _only(raw, {"first", "last"}, where)
    b = Break(_date(raw.get("first"), where), _date(raw.get("last"), where))
    if b.last < b.first:
        raise TripError(f"{where}: {b.last} is before {b.first}")
    return b


def _meals(raw: dict, name: str) -> dict[date, tuple[str, ...]]:
    where = f"{name}, meals"
    if not isinstance(raw, dict):
        raise TripError(f"{where}: write 'date: [breakfast, lunch, dinner]'")
    meals = {}
    for day, items in raw.items():
        items = [items] if isinstance(items, str) else items or []
        bad = [m for m in items if m not in MEALS]
        if bad or len(set(items)) != len(items):
            raise TripError(f"{where}, {day}: use each of {', '.join(MEALS)} at most once, got {items}")
        meals[_date(day, where)] = tuple(m for m in MEALS if m in items)
    return meals


def _cost(raw: dict, path: Path, number: int) -> Cost:
    where = f"{path.name}, cost {number}"
    _only(raw, COST_KEYS, where)
    kind = _need(raw, "kind", where)
    if kind not in COST_KINDS:
        raise TripError(f"{where}: 'kind' must be one of {', '.join(COST_KINDS)}")
    file = path.parent / str(raw["file"]) if raw.get("file") else None
    if file and not file.is_file():
        raise TripError(f"{where}: receipt not found: {file}")
    defaults = {"lodging": "Übernachtung", "transport": "Fahrt", "other": "Sonstiges"}
    return Cost(
        kind=kind,
        title=str(raw.get("title") or defaults[kind]),
        label=_need(raw, "label", where),
        amount=_money(raw.get("amount"), where),
        original=str(raw.get("original") or ""),
        on=_date(raw["date"], where) if raw.get("date") else None,
        file=file,
    )


def _check_dates(trip: Trip, name: str) -> None:
    private: set[date] = set()
    for b in trip.breaks:
        if b.first <= trip.first_day or b.last >= trip.last_day:
            raise TripError(f"{name}: break {b.first} to {b.last} must lie between the first and last day")
        days = {b.first + timedelta(days=i) for i in range(b.days)}
        if days & private:
            raise TripError(f"{name}: breaks overlap on {min(days & private)}")
        private |= days
    for day in trip.skip_days:
        if not trip.first_day <= day <= trip.last_day or day in private:
            raise TripError(f"{name}: skip_days has {day}, which is not a business day of this trip")
        if day in trip.meals:
            raise TripError(f"{name}: put the meals of {day} into the trip that claims the day")
    for day in trip.meals:
        if not trip.first_day <= day <= trip.last_day:
            raise TripError(f"{name}: meals on {day}, but the trip runs {trip.first_day} to {trip.last_day}")
        if day in private:
            raise TripError(f"{name}: meals on {day}, which is a private day")
