from datetime import date
from decimal import Decimal

import pytest

from reisekosten import checks, rates, trip

BERLIN = {"place": "Berlin", "country": "Deutschland"}
PARIS = {"place": "Paris", "country": "Frankreich", "city": "Paris"}
TOKYO = {"place": "Tokio", "country": "Japan", "city": "Tokio"}


def test_day_trip_needs_more_than_eight_hours(make):
    assert make("2026-03-02 08:00", [BERLIN], "2026-03-02 16:00").total == 0
    assert make("2026-03-02 08:00", [BERLIN], "2026-03-02 16:01").total == 14


def test_day_trip_abroad_uses_the_foreign_rate(make):
    assert make("2026-03-02 06:00", [PARIS], "2026-03-02 22:00").total == 39


def at(stop, when):
    return {**stop, "at": when}


def test_past_midnight_needs_a_word_about_the_night(make):
    late = ("2026-03-02 15:00", [BERLIN], "2026-03-03 00:40")
    with pytest.raises(trip.TripError, match="overnight"):
        make(*late)
    assert make(*late, overnight=True).total == 28
    assert make(*late, overnight=False).total == 14
    assert make("2026-03-02 18:00", [BERLIN], "2026-03-03 00:40", overnight=False).total == 0


def test_last_place_of_work_abroad_beats_a_later_stop_in_germany(make):
    zurich = {"place": "Zürich", "country": "Schweiz"}
    day = make("2026-03-02 06:00", [at(zurich, "2026-03-02 09:00"), at(BERLIN, "2026-03-02 15:00")], "2026-03-02 21:00")
    assert day.total == 47
    # Two full days in Berlin after Zürich: the last day is a German one.
    trip_ = make("2026-03-02 06:00", [at(zurich, "2026-03-02 09:00"), at(BERLIN, "2026-03-03 15:00")], "2026-03-05 21:00")
    assert [d.allowance for d in trip_.days] == [47, 28, 28, 14]
    assert any("German rate" in w for w in checks.warnings(trip_))


def test_bmf_example_two_trips_share_a_day(make):
    """BMF letter 2025-12-05: back from Straßburg, on to Kopenhagen the same day."""
    strasbourg = {"place": "Straßburg", "country": "Frankreich"}
    copenhagen = {"place": "Kopenhagen", "country": "Dänemark"}
    tuesday = date(2026, 3, 3)
    a = make("2026-03-01 08:00", [strasbourg], "2026-03-03 15:00", path="a.yaml", skip_days=[tuesday])
    b = make("2026-03-03 17:00", [copenhagen], "2026-03-05 18:00", path="b.yaml", meals={tuesday: ["breakfast"]})
    shared = next(d for d in b.days if d.on == tuesday)
    assert shared.allowance - shared.deduction == 35
    assert a.total == 36 + 53
    assert not any("claim" in w for w in checks.warnings(a, [b]) + checks.warnings(b, [a]))


def test_date_line(make):
    taipei = {"place": "Taipeh", "country": "Taiwan", "at": "2026-03-02 09:00"}
    sf = {"place": "San Francisco", "country": "Vereinigte Staaten von Amerika", "city": "San Francisco"}
    report = make("2026-03-01 09:00", [taipei, at(BERLIN, "2026-03-04 22:00"), at(sf, "2026-03-04 18:00")], "2026-03-06 09:00")
    assert report.days[3].rate.city == "San Francisco"
    assert any("date line" in w for w in checks.warnings(report))


def test_end_at_midnight_belongs_to_the_day_before(make):
    report = make("2026-03-02 08:00", [BERLIN], "2026-03-04 00:00")
    assert [d.on.day for d in report.days] == [2, 3]


def test_the_place_reached_before_midnight_sets_the_rate(make):
    report = make("2026-03-02 10:00", [{**TOKYO, "at": "2026-03-03 09:00"}], "2026-03-05 20:00")
    assert [(d.rate.country, d.allowance) for d in report.days] == [
        ("Deutschland", 14), ("Japan", 50), ("Japan", 50), ("Japan", 33),
    ]


def test_each_year_uses_its_own_table(make):
    peking = {"place": "Peking", "country": "China", "city": "Peking"}
    report = make("2025-12-30 08:00", [peking], "2026-01-02 20:00")
    assert [d.allowance for d in report.days] == [20, 30, 57, 38]


def test_meals_are_shares_of_the_full_rate_and_never_exceed_the_day(make):
    report = make(
        "2026-03-02 08:00", [BERLIN], "2026-03-04 18:00",
        meals={date(2026, 3, 3): ["breakfast"], date(2026, 3, 4): ["breakfast", "lunch", "dinner"]},
    )
    assert [d.deduction for d in report.days] == [0, Decimal("5.60"), 14]


def test_private_days_earn_nothing(make):
    report = make(
        "2026-03-02 08:00", [BERLIN], "2026-03-08 18:00",
        breaks=[{"first": date(2026, 3, 4), "last": date(2026, 3, 5)}],
    )
    assert report.total == 14 + 3 * 28 + 14


def test_unlisted_country_uses_luxembourg(make):
    report = make("2026-03-02 08:00", [{"place": "Nassau", "country": "Bahamas", "unlisted": True}], "2026-03-03 18:00")
    assert report.total == 84
    assert "Satz Luxemburg" in report.days[0].rate.label


def test_unlisted_countries_the_letter_names(make):
    guyana = {"place": "Georgetown", "country": "Guyana", "unlisted": True}
    assert make("2026-03-02 08:00", [guyana], "2026-03-03 18:00").total == 88


def test_missing_table_is_an_error_until_a_year_is_chosen(make):
    args = ("2031-03-02 08:00", [BERLIN], "2031-03-03 18:00")
    with pytest.raises(rates.RateError, match="No rate table for 2031"):
        make(*args)
    report = make(*args, rates_year=2026)
    assert report.total == 28
    assert any("2026 rates for days in 2031" in w for w in checks.warnings(report))


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"meals": {date(2026, 3, 9): ["lunch"]}}, "the trip runs"),
        ({"meals": {date(2026, 3, 3): ["brunch"]}}, "at most once"),
        ({"breaks": [{"first": date(2026, 3, 2), "last": date(2026, 3, 2)}]}, "between the first and last day"),
        ({"costs": [{"kind": "transport", "label": "Taxi", "amount": "12,50"}]}, "is not an amount"),
        ({"costs": [{"kind": "transport", "label": "Taxi", "amount": 5, "file": "no.pdf"}]}, "receipt not found"),
        ({"costs": [{"kind": "transport", "label": "Taxi", "amount": "1.250"}]}, "is not an amount"),
        ({"costs": [{"kind": "transport", "label": "Taxi", "amount": "12:30"}]}, "is not an amount"),
        ({"purpos": "x"}, "unknown field"),
    ],
)
def test_mistakes_in_the_file_are_named(make, fields, message):
    with pytest.raises(trip.TripError, match=message):
        make("2026-03-02 08:00", [BERLIN], "2026-03-04 18:00", **fields)


def test_two_stops_or_missing_times_are_refused(make):
    with pytest.raises(trip.TripError, match="at least one destination"):
        make("2026-03-02 08:00", [], "2026-03-04 18:00")
    with pytest.raises(trip.TripError, match="'at' is missing"):
        make("2026-03-02 08:00", [PARIS, BERLIN], "2026-03-04 18:00")


def test_repeated_keys_are_refused(tmp_path):
    file = tmp_path / "t.yaml"
    file.write_text("title: a\nmeals:\n  2026-03-02: [lunch]\n  '2026-03-02': [dinner]\n")
    with pytest.raises(trip.TripError, match="2026-03-02 appears twice"):
        trip.load(file)


def test_own_meals_are_flagged(make):
    costs = [{"kind": "other", "label": "Abendessen", "amount": 48}, {"kind": "transport", "label": "Taxi", "amount": 9}]
    found = checks.warnings(make("2026-03-02 08:00", [BERLIN], "2026-03-04 18:00", costs=costs))
    assert sum("looks like a meal" in w for w in found) == 1


def test_unknown_country_suggests_names(make):
    with pytest.raises(rates.RateError, match="Tschechische Republik"):
        make("2026-03-02 08:00", [{"place": "Prag", "country": "Tschechien"}], "2026-03-03 18:00")


def test_warns_when_a_city_rate_is_not_used(make):
    report = make("2026-03-02 08:00", [{"place": "Beijing", "country": "China"}], "2026-03-04 18:00")
    assert any("Peking" in w for w in checks.warnings(report))


def test_warns_when_a_day_is_claimed_twice(make):
    a = make("2026-03-02 08:00", [BERLIN], "2026-03-04 11:00", path="a.yaml")
    b = make("2026-03-04 12:00", [PARIS], "2026-03-06 18:00", path="b.yaml")
    assert any("2026-03-04 is also claimed" in w for w in checks.warnings(b, [a]))


def test_warns_after_three_months_at_one_place_across_trips(make):
    a = make("2026-01-05 08:00", [BERLIN], "2026-03-01 18:00", path="a.yaml")
    b = make("2026-03-10 08:00", [BERLIN], "2026-04-20 18:00", path="b.yaml")
    later = make("2026-04-10 08:00", [BERLIN], "2026-04-20 18:00", path="c.yaml")
    assert any("More than three months in Berlin" in w for w in checks.warnings(b, [a]))
    assert not any("three months" in w for w in checks.warnings(later, [a]))
