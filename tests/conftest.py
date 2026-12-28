from pathlib import Path

import pytest
import yaml

from reisekosten import calc, trip

HOME = {"place": "Ulm", "country": "Deutschland"}


@pytest.fixture
def make():
    """Build a report from a start, stops and an end, plus any other trip fields."""

    def build(start, stops, end, path="test.yaml", **fields):
        data = {
            "title": "Test",
            "traveler": "Test Person",
            "purpose": "Meeting",
            "stops": [{**HOME, "at": start}, *stops, {**HOME, "at": end}],
            **fields,
        }
        # Through YAML, so values arrive as they do from a file.
        text = yaml.safe_dump(data, sort_keys=False)
        return calc.calculate(trip.parse(yaml.load(text, Loader=trip._Loader), Path(path)))

    return build
