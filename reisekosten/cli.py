"""Command line: check a trip, write the PDF, look up or import rates."""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

from . import calc, checks, rates, render, trip
from .calc import Report

ROLES = {"first": "first day", "last": "last day", "between": "full day", "day_trip": "day trip"}


def _load(paths: list[str]) -> list[Report]:
    if len({Path(p).resolve() for p in paths}) < len(paths):
        raise trip.TripError("The same trip file is given twice")
    return [calc.calculate(trip.load(Path(p))) for p in paths]


def _home(reports: list[Report]) -> Path | None:
    """The traveller's own folder: the one that holds 'trips'. None for a file kept elsewhere."""
    homes = {next((p.parent for p in r.trip.path.resolve().parents if p.name == "trips"), None) for r in reports}
    if len(homes) > 1:
        raise trip.TripError("The trips are in different folders. Run the command once per folder")
    return homes.pop()


def _others(reports: list[Report], home: Path | None) -> list[Report]:
    """The traveller's other saved trips, for the checks across trips."""
    chosen = {r.trip.path.resolve() for r in reports}
    others = []
    for path in sorted((home / "trips").rglob("*.yaml")) if home else []:
        if path.resolve() in chosen:
            continue
        try:
            others.append(calc.calculate(trip.load(path)))
        except (trip.TripError, rates.RateError) as e:
            print(f"Note: {path.name} left out of the cross-trip checks: {e}", file=sys.stderr)
    return others


def _show(report: Report, others: list[Report]) -> None:
    t = report.trip
    print(f"\n{t.title}  ({t.first_day} to {t.last_day})")
    for d in report.days:
        meals = f"  minus {d.deduction:.2f} ({', '.join(d.meals)})" if d.meals else ""
        print(f"  {d.on:%a %Y-%m-%d}  {ROLES[d.role]:<9}  {d.allowance:>6.2f}{meals}  {d.rate.label}")
    for b in t.breaks:
        print(f"  private: {b.first} to {b.last}")
    print(f"  Allowances {report.allowance_total:.2f}, meals -{report.deduction_total:.2f}, costs {report.cost_total:.2f}")
    print(f"  Total {report.total:.2f} EUR, outstanding {report.outstanding:.2f} EUR")
    for w in checks.warnings(report, others):
        print(f"  CHECK: {w}")


def _slug(text: str) -> str:
    text = text.translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"}))
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-")


def _signature(home: Path | None, on: date) -> render.Signature:
    """Only ever the signature next to the traveller's own trips."""
    if not home:
        raise trip.TripError("--sign needs a trip file inside a 'trips' folder, with signature.png next to that folder")
    found = [p for p in (home / f"signature{s}" for s in (".png", ".jpg", ".jpeg")) if p.is_file()]
    if not found:
        raise trip.TripError(f"No signature found. Save it as {home / 'signature.png'}")
    return render.Signature(found[0], on)


def _check(args: argparse.Namespace) -> None:
    reports = _load(args.trips)
    others = _others(reports, _home(reports))
    for r in reports:
        _show(r, others + reports)


def _pdf(args: argparse.Namespace) -> None:
    reports = sorted(_load(args.trips), key=lambda r: r.trip.start)
    home = _home(reports)
    signature = _signature(home, args.date) if args.sign else None
    others = _others(reports, home)
    for r in reports:
        _show(r, others + reports)
    cover = None
    if args.eigenbeleg:
        if not args.company:
            raise trip.TripError("--eigenbeleg needs --company NAME")
        payees = {r.trip.traveler for r in reports}
        if len(payees) > 1:
            raise trip.TripError(f"One Eigenbeleg needs one payee, got {', '.join(sorted(payees))}")
        span = f"{reports[0].trip.first_day:%d.%m.%Y} - {max(r.trip.last_day for r in reports):%d.%m.%Y}"
        only_flat = not any(r.cost_total for r in reports)
        cover = render.Eigenbeleg(
            company=args.company,
            number=args.eigenbeleg,
            payee=payees.pop(),
            amount=sum((r.outstanding for r in reports), Decimal(0)),
            reason=args.reason
            or f"Siehe Anlage: Reisekostenabrechnungen{', gesetzliche Pauschalen' if only_flat else ''}. Reisen {span}",
            on=args.date,
        )
    elif len(reports) > 1:
        raise trip.TripError("Several trips in one PDF need a cover: add --eigenbeleg NUMBER")
    name = _slug(args.eigenbeleg) if cover else f"{reports[0].trip.first_day}-{_slug(reports[0].trip.title)}"
    out = Path(args.out) if args.out else (home or Path.cwd()) / "out" / f"{name}.pdf"
    render.write_pdf(reports, out, cover, signature)
    print(f"\nTotal for this PDF: {sum(r.outstanding for r in reports):.2f} EUR\n{out}")


def _rates(args: argparse.Namespace) -> None:
    rows = [r for r in rates.table(args.year).values() if args.country.casefold() in r.country.casefold()]
    if not rows:
        raise rates.RateError(f"Nothing in the {args.year} table contains '{args.country}'")
    for r in rows:
        print(f"{r.country} | {r.city or '-'} | full {r.full} | first/last {r.partial} | lodging {r.lodging}")


def _import(args: argparse.Namespace) -> None:
    path = rates.import_pdf(args.year, Path(args.pdf))
    print(f"{path}: {len(rates.table(args.year)) - 1} rows")
    for line in rates.changes(args.year):
        print(f"  {line}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="reisekosten", description=__doc__)
    sub = parser.add_subparsers(required=True)

    p = sub.add_parser("check", help="show the calculation day by day, with warnings")
    p.add_argument("trips", nargs="+")
    p.set_defaults(run=_check)

    p = sub.add_parser("pdf", help="write the PDF")
    p.add_argument("trips", nargs="+")
    p.add_argument("--out", help="default: out/<date>-<title>.pdf next to the trips folder")
    p.add_argument("--eigenbeleg", metavar="NUMBER", help="put an Eigenbeleg cover in front")
    p.add_argument("--company", help="company on the cover, required with --eigenbeleg")
    p.add_argument("--reason")
    p.add_argument("--date", type=date.fromisoformat, default=date.today(), help="date of the cover and the signature, default: today")
    p.add_argument("--sign", action="store_true", help="add signature.png from the traveller's folder, and the date")
    p.set_defaults(run=_pdf)

    p = sub.add_parser("rates", help="look up rates, e.g. 'rates 2026 China'")
    p.add_argument("year", type=int)
    p.add_argument("country", nargs="?", default="")
    p.set_defaults(run=_rates)

    p = sub.add_parser("import-rates", help="read a new BMF letter (PDF)")
    p.add_argument("year", type=int)
    p.add_argument("pdf")
    p.set_defaults(run=_import)

    args = parser.parse_args(argv)
    try:
        args.run(args)
    except (trip.TripError, rates.RateError, render.RenderError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
