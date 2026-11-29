"""Split a change in net sales between two periods into its contributors (SCRUM-143).

Pure Python on order figures already read by ``app.insights.metrics``: no database and no
language model. Each order's net sales are split three ways (by channel, by two-hour band
of the time it was placed, and by dish with order discounts as one more part), so in every
dimension the contributors add up exactly to the total change. Staff are never a dimension.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal
from uuid import UUID

# When the data cannot explain a change (AC3), only the totals are given, never a cause.
MIN_ORDERS = 5  # orders per currency in each period: fewer is too little to point at a cause
MIN_CHANGE_PERCENT = Decimal(3)  # a smaller move than this is ordinary variation
TOO_FEW_ORDERS = f"fewer than {MIN_ORDERS} orders in a period"
SMALL_CHANGE = f"a change under {MIN_CHANGE_PERCENT}%"
MIN_SHARE_PERCENT = Decimal(40)  # some dimension's top contributor explains this much ...
# ... and its own sales grew or fell this many points faster than the rest of that
# dimension, so a channel or dish that only moved along with everything else is never
# presented as the cause, however large its share of sales (90% dine-in included).
MIN_RATE_GAP_POINTS = Decimal(15)
# A contributor moving against the total is listed when it is at least MIN_SHARE_PERCENT
# of the change's size: hiding it would make the listed ones look like the whole story.

DIMENSIONS = ("channel", "hour", "dish")
PeriodName = Literal["explained", "compared"]


@dataclass
class Sale:
    """One order: its net sales and where they go in each dimension."""

    id: UUID
    period: PeriodName
    currency: str
    channel: str
    hour: int  # restaurant-time hour the order was placed
    gross: Decimal
    discount: Decimal
    dishes: dict[UUID, Decimal] = field(default_factory=dict)  # line sales per dish

    @property
    def net(self) -> Decimal:
        return self.gross - self.discount

    def parts(self) -> dict[str, Decimal]:
        """Contributor key -> amount; each dimension's amounts add up to the order's net."""
        parts = {f"channel:{self.channel}": self.net, f"hour:{self.hour - self.hour % 2}": self.net}
        parts.update((f"dish:{dish}", amount) for dish, amount in self.dishes.items())
        if self.discount:
            parts["discounts"] = -self.discount
        return parts

    def matches(self, key: str) -> bool:
        """Whether this order is behind contributor ``key`` (``total`` is every order)."""
        return key == "total" or key in self.parts()


@dataclass
class Contributor:
    key: str  # "channel:takeaway", "hour:20", "dish:<menu item id>" or "discounts"
    before: Decimal
    after: Decimal

    @property
    def change(self) -> Decimal:
        return self.after - self.before


@dataclass
class Explanation:
    """One currency: the totals, and the contributors only when the data explains the change."""

    before: Decimal
    after: Decimal
    contributors: list[Contributor] = field(default_factory=list)
    reason: str | None = None  # why no contributor is given

    @property
    def change(self) -> Decimal:
        return self.after - self.before


def dimension(key: str) -> str:
    return "dish" if key == "discounts" else key.split(":")[0]


def split(before: Iterable[Sale], after: Iterable[Sale]) -> dict[str, list[Contributor]]:
    """Every contributor per dimension; within a dimension their changes sum to the total's."""
    sums: dict[str, list[Decimal]] = defaultdict(lambda: [Decimal(0), Decimal(0)])
    for side, sales in enumerate((before, after)):
        for sale in sales:
            for key, amount in sale.parts().items():
                sums[key][side] += amount
    found: dict[str, list[Contributor]] = {name: [] for name in DIMENSIONS}
    for key, (old, new) in sums.items():
        found[dimension(key)].append(Contributor(key, old, new))
    return found


def _rate(change: Decimal, before: Decimal) -> Decimal:
    """Percent growth from ``before``; a contributor that is new (or gone to zero from
    nothing) grows infinitely in its direction. Discounts are negative: their size counts."""
    if before:
        return change * 100 / abs(before)
    return Decimal(0) if not change else Decimal("Infinity").copy_sign(change)


def stands_out(part: Contributor, total: Decimal, old: Decimal) -> bool:
    """Whether ``part`` grew or fell clearly faster, in the total's direction, than the
    rest of its dimension (whose amounts add up to the total with it)."""
    gap = _rate(part.change, part.before) - _rate(total - part.change, old - part.before)
    return (gap if total > 0 else -gap) >= MIN_RATE_GAP_POINTS


def explain(
    before: list[Sale], after: list[Sale], limit: int, label: Callable[[str], str]
) -> Explanation:
    """Per dimension whose top contributor stands out: up to ``limit`` contributors moving
    the same way as the total change that each stand out, largest first (ties by label),
    then up to ``limit`` large ones moving against it; or none, with the reason the data
    does not explain the change."""
    found = Explanation(
        sum((sale.net for sale in before), Decimal(0)),
        sum((sale.net for sale in after), Decimal(0)),
    )
    total, old = found.change, found.before
    if min(len(before), len(after)) < MIN_ORDERS:
        found.reason = f"fewer than {MIN_ORDERS} orders in a period"
    elif old <= 0:
        found.reason = "no earlier net sales to compare with"
    elif abs(total) * 100 < MIN_CHANGE_PERCENT * old:
        found.reason = f"a change under {MIN_CHANGE_PERCENT}%"
    if found.reason:
        return found
    for parts in split(before, after).values():
        if len(parts) < 2:
            continue  # one channel, band or dish only: it cannot single out a cause
        ranked = sorted(parts, key=lambda part: (-abs(part.change), label(part.key)))
        movers = [part for part in ranked if part.change * total > 0]
        # Only a dimension whose top contributor stands out is listed: one that merely
        # moved with everything else (most sales are dine-in, so dine-in fell most) is not
        # a cause and is never shown as one; nor is a smaller one that did the same.
        if not movers or movers[0].change * 100 / total < MIN_SHARE_PERCENT:
            continue
        if not stands_out(movers[0], total, old):
            continue
        found.contributors += [part for part in movers if stands_out(part, total, old)][:limit]
        found.contributors += [
            part
            for part in ranked
            if part.change * total < 0
            and part.change.copy_abs() * 100 >= MIN_SHARE_PERCENT * total.copy_abs()
        ][:limit]
    if not found.contributors:
        found.reason = "no channel, time of day or dish stands out"
    return found


def explain_each(
    before: list[Sale], after: list[Sale], limit: int, label: Callable[[str], str]
) -> dict[str, Explanation]:
    """``explain`` per currency: USD and LBP are never added together."""
    currencies = sorted({sale.currency for sale in [*before, *after]})
    return {
        currency: explain(
            [sale for sale in before if sale.currency == currency],
            [sale for sale in after if sale.currency == currency],
            limit,
            label,
        )
        for currency in currencies
    }
