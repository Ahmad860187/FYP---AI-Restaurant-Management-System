"""Deterministic synthetic facts for SCRUM-155; no database, clock or model calls."""

import hashlib
import json
import random
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from scripts.seed import MENU, seed_id

VERSION = 2
DAYS = 90
HOURS = (12, 13, 14, 19, 20, 21, 22, 1)
BOWL = "history_bowl"
BOWL_PRICE = Decimal("20.00")
OLD_COST = Decimal("0.020000")
NEW_COST = Decimal("0.028000")
MARGIN_TARGET = Decimal("70")
STATION_TIMES = {
    "cold": ((4, 8), (1, 2)),
    "grill": ((8, 14), (2, 5)),
    "fryer": ((5, 9), (1, 4)),
    "bar": ((1, 4), (1, 2)),
    "pastry": ((2, 5), (1, 3)),
}
RATE = Decimal("89500")  # Synthetic LBP per USD, never a live exchange-rate claim.


def history_id(key: str) -> UUID:
    return seed_id("history155:" + key)


def canonical(value) -> str:
    def encode(item):
        if isinstance(item, Decimal):
            return format(item.normalize(), "f")
        if isinstance(item, datetime):
            return item.astimezone(UTC).isoformat()
        if isinstance(item, (date, UUID)):
            return str(item)
        raise TypeError(type(item).__name__)

    return json.dumps(value, default=encode, sort_keys=True, separators=(",", ":"))


def checksum(value) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


@dataclass(frozen=True)
class History:
    seed: int
    end: date

    def __post_init__(self):
        if type(self.seed) is not int or not 0 <= self.seed <= 2**31 - 1:
            raise ValueError("seed must be an integer between 0 and 2147483647.")
        if type(self.end) is not date or self.end < date(2000, 4, 1):
            raise ValueError("end date must be a date on or after 2000-04-01.")

    @property
    def start(self) -> date:
        return self.end - timedelta(days=DAYS - 1)

    @property
    def price_day(self) -> date:
        return self.end - timedelta(days=13)

    @property
    def giveaway_start(self) -> date:
        return self.end - timedelta(days=6)

    @property
    def sold_out_day(self) -> date:
        # The last completed Saturday (may be the end date itself).
        return self.end - timedelta(days=(self.end.weekday() - 5) % 7)

    def id(self, key: str) -> UUID:
        return history_id(f"v{VERSION}:{self.seed}:{self.end}:{key}")

    def parameters(self) -> dict:
        return {
            "version": VERSION,
            "seed": self.seed,
            "start": str(self.start),
            "end": str(self.end),
        }

    def events(self) -> dict:
        return {
            "ingredient_price_rise": {
                "date": str(self.price_day),
                "ingredient_id": str(history_id("chicken")),
                "dish_id": str(history_id("bowl")),
                "old_unit_cost_usd": OLD_COST,
                "new_unit_cost_usd": NEW_COST,
                "rise_percent": Decimal("40"),
                "dish_price_usd": BOWL_PRICE,
                "dish_cost_before_usd": Decimal("5.20"),
                "dish_cost_after_usd": Decimal("7.20"),
                "margin_target_percent": MARGIN_TARGET,
                "margin_before_percent": Decimal("74"),
                "margin_after_percent": Decimal("64"),
            },
            "slow_station": {
                "from": str(self.price_day),
                "through": str(self.end),
                "station": "Grill",
                "weekdays": ["Saturday", "Sunday"],
                "hours": [20, 21],
                "normal_preparation_minutes": list(STATION_TIMES["grill"][0]),
                "planted_preparation_minutes": [35, 45],
            },
            "peak_sell_out": {
                "date": str(self.sold_out_day),
                "dish_id": str(history_id("bowl")),
                "local_start": "20:00",
                "local_end": "22:00",
                "hours": 2,
            },
            "giveaway_week": {
                "from": str(self.giveaway_start),
                "through": str(self.end),
                "discount_percent": 60,
                "reason": "Manager goodwill",
                "normal_discount": "10% on approximately one order in twelve",
            },
        }

    def timing(self, key: str, position: int, station: str, *, slow: bool) -> tuple[int, int, int]:
        """Independent deterministic queue/preparation/service times for each station line."""
        rng = random.Random(f"history155:v{VERSION}:{self.seed}:{key}:{position}:{station}")
        preparation, queue = STATION_TIMES[station]
        return (
            rng.randint(*queue),
            rng.randint(*((35, 45) if slow else preparation)),
            rng.randint(1, 3),
        )

    def orders(self):
        """Balanced service hours with small seeded variation; Saturday/Sunday are busier."""
        for offset in range(DAYS):
            day = self.start + timedelta(days=offset)
            rng = random.Random(f"history155:v{VERSION}:{self.seed}:{day}")
            serial = 0
            for hour in HOURS:
                count = (6 if day.weekday() >= 5 else 4) if hour in (13, 20, 21) else 2
                count += rng.randrange(2)
                for index in range(count):
                    serial += 1
                    # Today's cake run-out is not evidence that it was unavailable
                    # throughout the preceding 90 days. Include pastry history too.
                    choices = list(MENU)
                    bowl_sold_out = day == self.sold_out_day and hour in (20, 21)
                    if not bowl_sold_out:
                        choices.append(BOWL)
                    # Ensure the costed dish and each station have measurable history.
                    first = BOWL if index == 0 and not bowl_sold_out else rng.choice(choices)
                    dishes = [first, *rng.sample([key for key in choices if key != first], 1)]
                    yield {
                        "key": f"{day}:{serial}",
                        "day": day,
                        "hour": hour,
                        "minute": (index * 60 // count) + rng.randrange(max(1, 60 // count)),
                        "channel": "takeaway" if rng.randrange(3) == 0 else "dine_in",
                        "table": f"T{rng.randint(1, 12)}",
                        "number": serial,
                        "lines": [(key, rng.randint(1, 2)) for key in dishes],
                        "discount_percent": 60
                        if day >= self.giveaway_start
                        else (10 if rng.randrange(12) == 0 else 0),
                        "currency": "LBP" if serial % 3 == 0 else "USD",
                        "method": "card" if serial % 3 == 1 else "cash",
                    }
