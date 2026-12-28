"""Warnings about what a tax office might question. They never change the numbers."""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, time, timedelta

from . import rates
from .calc import Report

FOUR_WEEKS = timedelta(weeks=4)
MEAL_WORDS = re.compile(
    r"essen\b|frühstück|mahlzeit|verpflegung|restaurant|bewirtung|café|imbiss|"
    r"\b(food|meals?|breakfast|lunch|dinner|coffee|kaffee|snacks?)\b",
    re.IGNORECASE,
)


def _place(text: str) -> str:
    return text.split(",")[0].strip().casefold()


def _add_months(day: date, months: int) -> date:
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    for d in (day.day, 30, 29, 28):
        try:
            return date(year, month, d)
        except ValueError:
            continue
    raise AssertionError


def warnings(report: Report, others: Iterable[Report] = ()) -> list[str]:
    trip = report.trip
    others = [o for o in others if o.trip.traveler == trip.traveler and o.trip.path != trip.path]
    found: list[str] = []

    if not trip.purpose:
        found.append("No business purpose. Say who you met or what the work was.")

    if len({_place(s.place) for s in trip.stops}) == 1:
        found.append(
            f"Start, destination and end are all '{trip.stops[0].place}'. Allowances need an absence "
            "from home and from the regular place of work."
        )

    for year in sorted({d.on.year for d in report.days}):
        if trip.rates_year and trip.rates_year != year:
            found.append(f"Uses the {trip.rates_year} rates for days in {year}. Recalculate if {year} is published.")

    for stop, following in zip(trip.stops, trip.stops[1:]):
        if not following.timed:
            found.append(f"No arrival time for '{following.place}': counted as reached on {following.at:%Y-%m-%d}.")
        if following.at < stop.at:
            found.append(f"'{following.place}' is reached before '{stop.place}' by the clock. Right only over the date line.")
    if trip.end.time() == time(0):
        found.append(f"Ends at 00:00: {trip.last_day} counts as the last day. Enter the real time if you got home later.")

    for day in {d.on for d in report.days}:
        i = max((i for i, s in enumerate(trip.stops[:-1]) if s.at.date() <= day), default=0)
        here, before = trip.stops[i], trip.stops[i - 1]
        if (i > 1 and trip.first_day < day < trip.last_day and here.at.date() == day
                and here.country == rates.GERMANY and before.country != rates.GERMANY):
            found.append(
                f"{day}: from {before.place} to {here.place}. Uses the German rate. If you still worked in "
                f"{before.place} that day, the foreign rate may apply (§ 9 Abs. 4a Satz 5 EStG): ask the tax adviser."
            )

    breakfast = any("breakfast" in m for m in trip.meals.values())
    for c in trip.costs:
        if MEAL_WORDS.search(f"{c.title} {c.label}"):
            found.append(f"'{c.label}' looks like a meal. The allowance already covers the traveller's own meals.")
        if c.kind == "lodging" and not breakfast:
            found.append(f"'{c.label}': if the price includes breakfast, enter the breakfasts under 'meals'.")
        if c.on and not trip.first_day - timedelta(days=365) <= c.on <= trip.last_day + timedelta(days=60):
            found.append(f"'{c.label}' is dated {c.on}, far from the trip.")

    seen = set()
    for d in report.days:
        own = rates.cities(d.rate.year, d.stop.country) if not d.stop.unlisted else []
        if own and not d.stop.city and d.stop.place not in seen:
            seen.add(d.stop.place)
            found.append(
                f"'{d.stop.place}' uses the general rate for {d.stop.country}. Own rates exist for: {', '.join(own)}."
            )

    mine = {d.on: d for d in report.days}
    for other in others:
        for d in other.days:
            if d.on in mine and d.allowance and mine[d.on].allowance:
                found.append(
                    f"{d.on} is also claimed in '{other.trip.title}' ({d.allowance} EUR, here "
                    f"{mine[d.on].allowance} EUR). Only the higher allowance counts for one day: "
                    "put the date under 'skip_days' in the trip with the lower one."
                )
    claimed = {d.on for o in others for d in o.days}
    for day in trip.skip_days:
        if day not in claimed:
            found.append(f"{day} is under 'skip_days', but no other trip claims it.")

    found += _three_months(report, others)
    return found


def _three_months(report: Report, others: list[Report]) -> list[str]:
    """The allowance ends after three months at one place. Four weeks away restart the clock."""
    found = []
    mine = {d.on for d in report.days}
    for place in dict.fromkeys(_place(d.stop.place) for d in report.days):
        days = sorted({d.on for r in (report, *others) for d in r.days if _place(d.stop.place) == place})
        begin = previous = days[0]
        for day in days:
            if day - previous > FOUR_WEEKS:
                begin = day
            previous = day
            if day in mine and day >= _add_months(begin, 3):
                found.append(
                    f"More than three months in {place.title()} (since {begin}). "
                    f"No allowance from {_add_months(begin, 3)} unless you were away for four weeks."
                )
                break
    return found
