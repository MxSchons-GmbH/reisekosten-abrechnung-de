import pytest

from reisekosten import rates


@pytest.mark.parametrize("year", rates.available_years())
def test_tables_are_complete_and_plausible(year):
    rows = [r for r in rates.table(year).values() if r.country != rates.GERMANY]
    assert len(rows) >= 214
    rates._verify(rows)


# Read off the BMF PDFs by eye.
@pytest.mark.parametrize(
    ("year", "country", "city", "full", "partial"),
    [
        (2024, "China", "Hongkong", 71, 48),
        (2025, "Afghanistan", None, 30, 20),
        (2025, "Vereinigtes Königreich von Großbritannien und Nordirland", None, 52, 35),
        (2026, "China", "Hongkong", 83, 56),
        (2026, "Korea, Republik", None, 39, 26),
        (2026, "Zypern", None, 42, 28),
    ],
)
def test_known_rates(year, country, city, full, partial):
    r = rates.lookup(year, country, city)
    assert (r.full, r.partial) == (full, partial)


def test_misread_rows_are_refused():
    rows = [r for r in rates.table(2026).values() if r.country != rates.GERMANY]
    bad = rates.Rate(2026, "Albanien   33  22 Algerien", "", 47, 32, 120)
    with pytest.raises(rates.RateError, match="Misread name"):
        rates._verify([*rows, bad])


def test_changes_against_the_year_before():
    assert "changed: China / Hongkong (71, 48, 169) -> (83, 56, 209)" in rates.changes(2026)
    assert "gone: China / Kanton" in rates.changes(2026)


def test_wrong_year_is_refused():
    with pytest.raises(rates.RateError, match="not the BMF table for 2027"):
        rates.parse_bmf_text("Übersicht über die ab 1. Januar 2026 geltenden Pauschbeträge", 2027)
