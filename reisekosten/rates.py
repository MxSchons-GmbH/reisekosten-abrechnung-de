"""Per diem rates: one CSV per year, taken from the BMF letter of that year."""

from __future__ import annotations

import csv
import difflib
import re
import subprocess
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path

RATES_DIR = Path(__file__).resolve().parent.parent / "rates"
GERMANY = "Deutschland"
REST = "im Übrigen"
UNLISTED_FALLBACK = "Luxemburg"
# Named in the text of the BMF letters for 2024, 2025 and 2026.
UNLISTED = {"Mikronesien": "Philippinen"} | dict.fromkeys(
    ("Antigua und Barbuda", "Dominica", "Grenada", "Guyana", "St. Kitts und Nevis", "St. Lucia",
     "St. Vincent und Grenadinen", "Suriname"),
    "Trinidad und Tobago",
)


class RateError(ValueError):
    pass


@dataclass(frozen=True)
class Rate:
    year: int
    country: str
    city: str  # "" when the country has a single rate
    full: int  # 24 hours away
    partial: int  # arrival or departure day, or a day trip over 8 hours
    lodging: int

    @property
    def label(self) -> str:
        if self.city in ("", REST):
            return self.country
        return f"{self.country} - {self.city}"


# § 9 Abs. 4a Satz 3 EStG, unchanged since 2020. Lodging: R 9.7 Abs. 3 LStR.
def _germany(year: int) -> Rate:
    return Rate(year, GERMANY, "", 28, 14, 20)


def available_years() -> list[int]:
    return sorted(int(p.stem) for p in RATES_DIR.glob("[0-9]*.csv"))


@cache
def table(year: int) -> dict[tuple[str, str], Rate]:
    path = RATES_DIR / f"{year}.csv"
    if not path.exists():
        years = ", ".join(map(str, available_years()))
        raise RateError(
            f"No rate table for {year} (have: {years}). Import the BMF letter with "
            f"'reisekosten import-rates {year} <pdf>'. If it is not published yet, set "
            f"'rates_year: {available_years()[-1]}' in the trip file."
        )
    with path.open(encoding="utf-8", newline="") as f:
        rows = [
            Rate(year, r["country"], r["city"], int(r["full"]), int(r["partial"]), int(r["lodging"]))
            for r in csv.DictReader(f)
        ]
    rates = {(r.country, r.city): r for r in rows}
    rates[(GERMANY, "")] = _germany(year)
    return rates


def cities(year: int, country: str) -> list[str]:
    return [city for (c, city) in table(year) if c == country and city not in ("", REST)]


def lookup(year: int, country: str, city: str | None = None, unlisted: bool = False) -> Rate:
    rates = table(year)
    countries = sorted({c for c, _ in rates})
    if unlisted:
        if country in countries:
            raise RateError(f"'{country}' is in the {year} table, so remove 'unlisted: true'.")
        source = UNLISTED.get(country, UNLISTED_FALLBACK)
        base = rates[(source, "")]
        return Rate(year, f"{country} (Satz {source})", "", base.full, base.partial, base.lodging)
    if country not in countries:
        close = difflib.get_close_matches(country, countries, n=3, cutoff=0.5)
        hint = f" Did you mean: {', '.join(close)}?" if close else ""
        raise RateError(
            f"'{country}' is not in the {year} table.{hint} Use the German name from the table. "
            "For an overseas territory (Puerto Rico, Réunion) use the mother country. "
            "If the country really is not in the BMF PDF, add 'unlisted: true'."
        )
    own = cities(year, country)
    if city:
        if (country, city) not in rates:
            raise RateError(
                f"'{country}' has no own rate for '{city}' in {year}. "
                + (f"Own rates: {', '.join(own)}." if own else "Leave 'city' out.")
            )
        return rates[(country, city)]
    return rates.get((country, "")) or rates[(country, REST)]


_ROW = re.compile(r"^(?P<name>\S.*?)\s{2,}(?P<full>\d+)\s+(?P<partial>\d+)\s+(?P<lodging>\d+)\s*$")
_NOISE = re.compile(
    r"Übersicht über|Verpflegungsmehr|Änderungen gegenüber|Pauschbeträge für|aufwendungen|bei einer|"
    r"Abwesen|heitsdauer|Übernach|tungskosten|24 Stunden|Kalendertag|8 Stunden|^\s*Land\b|^[\s€]*$|^\s*\d+\s*$"
)


def parse_bmf_text(text: str, year: int) -> list[Rate]:
    """Parse `pdftotext -layout` output of a BMF letter."""
    heading = f"Übersicht über die ab 1. Januar {year} geltenden"
    if heading not in text:
        raise RateError(f"This is not the BMF table for {year}: heading '{heading}…' not found.")
    rows: list[Rate] = []
    country = ""  # country whose city rows follow
    pending = ""  # name that wraps over two lines
    for line in text[text.index(heading) :].splitlines():
        line = line.replace("\f", "").rstrip()
        if _NOISE.search(line) and not _ROW.match(line.strip()):
            continue
        match = _ROW.match(line.strip())
        name = match["name"] if match else line.strip()
        is_city = name.startswith(("–", "-"))
        name = name.lstrip("–- ").strip()
        if not match:
            if is_city:
                raise RateError(f"City row without numbers: {line!r}")
            if (rows[-1].city if rows else "") == "Paris" and name.startswith("Departments"):
                continue
            if name == "Volksrepublik":  # second line of "Korea, Demokratische"
                rows[-1] = replace(rows[-1], country=f"{rows[-1].country} {name}")
                continue
            pending = f"{pending} {name}".strip()
            country = pending
            continue
        values = int(match["full"]), int(match["partial"]), int(match["lodging"])
        if is_city:
            if name.startswith("Paris"):
                name = "Paris"
            rows.append(Rate(year, country, name, *values))
            pending = ""
        else:
            country = f"{pending} {name}".strip()
            pending = ""
            rows.append(Rate(year, country, "", *values))
    rows = [replace(r, country=r.country.removesuffix(" (USA)")) for r in rows]
    _verify(rows)
    return rows


def _verify(rows: list[Rate]) -> None:
    keys = [(r.country, r.city) for r in rows]
    duplicates = {k for k in keys if keys.count(k) > 1}
    if duplicates:
        raise RateError(f"Rows read twice: {sorted(duplicates)}")
    for r in rows:
        if re.search(r"\d|\s{2}", r.country + r.city):
            raise RateError(f"Misread name: '{r.country}' '{r.city}'")
    if len(rows) < 200:
        raise RateError(f"Only {len(rows)} rows found, expected over 200. Has the layout changed?")
    for r in rows:
        # The partial rate is two thirds of the full rate, rounded to a whole euro.
        if abs(r.partial - r.full * 2 / 3) >= 1:
            raise RateError(f"{r.label}: {r.partial} is not two thirds of {r.full}. Misread row?")
    for country in {r.country for r in rows if r.city}:
        if (country, REST) not in keys:
            raise RateError(f"{country} has city rates but no '{REST}' row.")


def changes(year: int) -> list[str]:
    """What differs from the year before, to compare with the bold print in the PDF."""
    if year - 1 not in available_years():
        return []
    old, new = table(year - 1), table(year)
    lines = [f"gone: {' / '.join(filter(None, k))}" for k in old if k not in new]
    lines += [f"new: {' / '.join(filter(None, k))}" for k in new if k not in old]
    for key in new:
        if key in old:
            a, b = old[key], new[key]
            before, after = (a.full, a.partial, a.lodging), (b.full, b.partial, b.lodging)
            if before != after:
                lines.append(f"changed: {' / '.join(filter(None, key))} {before} -> {after}")
    return lines


def import_pdf(year: int, pdf: Path) -> Path:
    text = subprocess.run(
        ["pdftotext", "-layout", str(pdf), "-"], check=True, capture_output=True, text=True
    ).stdout
    rows = parse_bmf_text(text, year)
    path = RATES_DIR / f"{year}.csv"
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["country", "city", "full", "partial", "lodging"])
        writer.writerows([r.country, r.city, r.full, r.partial, r.lodging] for r in rows)
    table.cache_clear()
    return path
