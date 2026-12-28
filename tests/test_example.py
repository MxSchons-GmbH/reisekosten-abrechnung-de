"""The example trip, worked out by hand from the 2026 table and docs/rules.md."""

from decimal import Decimal
from pathlib import Path

from reisekosten import calc, trip

EXAMPLE = Path(__file__).parent.parent / "example" / "trips" / "2026-03-09-paris-wien.yaml"


def test_the_example_trip():
    report = calc.calculate(trip.load(EXAMPLE))
    # Paris 39 and 58, Vienna twice 50 (reached before midnight on the 11th), home from Vienna 33.
    assert [d.allowance for d in report.days] == [39, 58, 50, 50, 33]
    # Lunch 40 % of 58, breakfast 20 % of 50.
    assert report.deduction_total == Decimal("33.20")
    assert report.total == Decimal("221.30")
