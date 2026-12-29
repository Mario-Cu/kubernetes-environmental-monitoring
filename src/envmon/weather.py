"""Made-up weather: a daily cycle, a different place for each station, and noise."""

from __future__ import annotations

import math
import random

# Mean temperature (°C) and mean humidity (%) of each place.
PLACES = ((22.0, 46.0), (17.0, 60.0), (12.5, 73.0))


class Weather:
    def __init__(self, place: int, day_seconds: float, rng: random.Random | None = None) -> None:
        self.temperature, self.humidity = PLACES[place % len(PLACES)]
        self.day_seconds = day_seconds
        self.rng = rng or random.Random()
        self.drift = 0.0

    def at(self, seconds: float) -> tuple[float, float]:
        """Temperature and humidity at a moment. Humidity falls as the air warms up."""
        # Slow, correlated noise: real air does not jump ten degrees between readings.
        self.drift = 0.9 * self.drift + self.rng.gauss(0, 0.09)
        warmth = math.sin(2 * math.pi * seconds / self.day_seconds) + self.drift
        temperature = self.temperature + 3.5 * warmth
        humidity = self.humidity - 9.0 * warmth + self.rng.gauss(0, 0.3)
        return round(temperature, 2), round(min(100.0, max(0.0, humidity)), 1)
