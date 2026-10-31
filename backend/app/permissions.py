"""Known action keys. Unknown actions are never authorized by an owner wildcard."""

SENSITIVE = frozenset(
    {
        "discounts.apply",
        "orders.void",
        "payments.refund",
        "menu.prices.update",
        "reports.read",
    }
)
OPERATIONAL = frozenset({"orders.read", "orders.create", "kitchen.read", "kitchen.update"})
PERMISSIONS = SENSITIVE | OPERATIONAL
DEFAULT_ROLES = {
    "Manager": OPERATIONAL,
    "Waiter": frozenset({"orders.read", "orders.create"}),
    "Cashier": frozenset({"orders.read", "orders.create"}),
    "Kitchen": frozenset({"kitchen.read", "kitchen.update"}),
}
