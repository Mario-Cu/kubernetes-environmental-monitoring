import itertools
import random

from envmon.station import place_of
from envmon.weather import Weather


def test_plausible_smooth_and_different_in_each_place() -> None:
    means = []
    for place in range(3):
        weather = Weather(place, day_seconds=300, rng=random.Random(1))
        readings = [weather.at(second) for second in range(600)]
        temperatures = [t for t, _ in readings]
        assert all(-10 < t < 45 and 0 <= h <= 100 for t, h in readings)
        assert max(abs(a - b) for a, b in itertools.pairwise(temperatures)) < 3
        means.append(sum(temperatures) / len(temperatures))
    assert means == sorted(means, reverse=True)


def test_place_comes_from_the_pod_name() -> None:
    assert [place_of(name) for name in ("station-0", "station-12", "roof", "a-b")] == [0, 12, 0, 0]
