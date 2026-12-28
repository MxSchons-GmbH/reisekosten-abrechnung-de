"""From a trip to days, allowances, deductions and totals. The rules are in docs/rules.md."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from . import rates
from .rates import GERMANY, Rate
from .trip import MEALS, Stop, Trip

MEAL_SHARE = {"breakfast": Decimal("0.20"), "lunch": Decimal("0.40"), "dinner": Decimal("0.40")}


@dataclass(frozen=True)
class Day:
    on: date
    stop: Stop
    rate: Rate
    role: str  # "first", "between", "last", "day_trip"
    full: bool
    allowance: Decimal
    meals: tuple[str, ...]
    deduction: Decimal


@dataclass(frozen=True)
class AllowanceLine:
    role: str
    count: int
    full: bool
    label: str
    each: Decimal
    amount: Decimal


@dataclass(frozen=True)
class MealLine:
    label: str
    counts: dict[str, int]
    amount: Decimal


@dataclass(frozen=True)
class Report:
    trip: Trip
    days: tuple[Day, ...]
    allowances: tuple[AllowanceLine, ...]
    meal_lines: tuple[MealLine, ...]
    allowance_total: Decimal
    deduction_total: Decimal
    cost_total: Decimal

    @property
    def per_diem(self) -> Decimal:
        return self.allowance_total - self.deduction_total

    @property
    def total(self) -> Decimal:
        return self.per_diem + self.cost_total

    @property
    def outstanding(self) -> Decimal:
        return self.total - self.trip.paid


def _stop_for(trip: Trip, day: date) -> Stop:
    """The place reached before midnight. On the last day: the last place of work."""
    places = trip.stops[:-1]
    if day != trip.last_day:
        return [s for s in places if s.at.date() <= day][-1]
    # Work abroad and in Germany on the last day: the last place of work abroad decides
    # (§ 9 Abs. 4a Satz 5 EStG).
    for i in range(len(places) - 1, 0, -1):
        if places[i].country != GERMANY:
            return places[i]
        if places[i].at.date() != day:
            break
    return places[-1]


def _day(trip: Trip, on: date) -> Day:
    stop = _stop_for(trip, on)
    rate = rates.lookup(trip.rates_year or on.year, stop.country, stop.city, stop.unlisted)
    first, last = on == trip.first_day, on == trip.last_day
    if first and last:
        role = "day_trip"
    elif first:
        role = "first"
    elif last:
        role = "last"
    else:
        role = "between"
    full = role == "between" or (first and trip.continues_before) or (last and trip.continues_after)
    if role == "day_trip":
        full = trip.continues_before and trip.continues_after
    if role == "day_trip" and not (trip.continues_before or trip.continues_after):
        allowed = trip.end - trip.start > timedelta(hours=8)
    else:
        allowed = True
    allowance = Decimal(rate.full if full else rate.partial) if allowed else Decimal(0)
    meals = trip.meals.get(on, ())
    # Shares of the full-day rate, but never more than the day's allowance.
    deduction = min(sum((MEAL_SHARE[m] * rate.full for m in meals), Decimal(0)), allowance)
    return Day(on, stop, rate, role, full, allowance, meals, deduction)


def _night_out(trip: Trip) -> Day:
    """Past midnight without sleeping away: the hours add up to one day trip, on the longer day."""
    midnight = datetime.combine(trip.last_day, time(0))
    on = trip.first_day if midnight - trip.start >= trip.end - midnight else trip.last_day
    stop = _stop_for(trip, trip.last_day)
    rate = rates.lookup(trip.rates_year or on.year, stop.country, stop.city, stop.unlisted)
    allowance = Decimal(rate.partial if trip.end - trip.start > timedelta(hours=8) else 0)
    eaten = {m for meals in trip.meals.values() for m in meals}
    meals = tuple(m for m in MEALS if m in eaten)
    deduction = min(sum((MEAL_SHARE[m] * rate.full for m in meals), Decimal(0)), allowance)
    return Day(on, stop, rate, "day_trip", False, allowance, meals, deduction)


def calculate(trip: Trip) -> Report:
    left_out = {b.first + timedelta(days=i) for b in trip.breaks for i in range(b.days)} | set(trip.skip_days)
    length = (trip.last_day - trip.first_day).days + 1
    dates = [trip.first_day + timedelta(days=i) for i in range(length)]
    days = tuple(_day(trip, d) for d in dates if d not in left_out) if trip.overnight else (_night_out(trip),)
    return Report(
        trip=trip,
        days=days,
        allowances=tuple(_allowance_lines(days)),
        meal_lines=tuple(_meal_lines(days)),
        allowance_total=sum((d.allowance for d in days), Decimal(0)),
        deduction_total=sum((d.deduction for d in days), Decimal(0)),
        cost_total=sum((c.amount for c in trip.costs), Decimal(0)),
    )


def _allowance_lines(days: tuple[Day, ...]) -> list[AllowanceLine]:
    groups: Counter = Counter((d.role, d.full, d.rate.label, d.allowance) for d in days)
    return [
        AllowanceLine(role, n, full, label, each, each * n)
        for (role, full, label, each), n in groups.items()
    ]


def _meal_lines(days: tuple[Day, ...]) -> list[MealLine]:
    lines: dict[str, tuple[Counter, Decimal]] = {}
    for d in days:
        if d.meals:
            counts, amount = lines.get(d.rate.label, (Counter(), Decimal(0)))
            lines[d.rate.label] = (counts + Counter(d.meals), amount + d.deduction)
    return [
        MealLine(label, {m: c[m] for m in MEALS if c[m]}, amount) for label, (c, amount) in lines.items()
    ]
