"""Known action keys. Unknown actions are never authorized by an owner wildcard."""

PAYROLL_READ = "staff.payroll.read"

SENSITIVE = frozenset(
    {
        "discounts.apply",
        "orders.void",
        "payments.refund",
        "menu.prices.update",
        "reports.read",
        PAYROLL_READ,
    }
)
OPERATIONAL = frozenset({"orders.read", "orders.create", "kitchen.read", "kitchen.update"})
SCHEDULE_MANAGE = "staff.schedule.manage"
RECIPE_MANAGE = "menu.recipes.manage"
PREP_TIME_MANAGE = "kitchen.prep_time.manage"
PERMISSIONS = SENSITIVE | OPERATIONAL | {SCHEDULE_MANAGE, RECIPE_MANAGE, PREP_TIME_MANAGE}
DEFAULT_ROLES = {
    "Manager": OPERATIONAL | {SCHEDULE_MANAGE, RECIPE_MANAGE},
    "Waiter": frozenset({"orders.read", "orders.create"}),
    "Cashier": frozenset({"orders.read", "orders.create"}),
    "Kitchen": frozenset({"kitchen.read", "kitchen.update"}),
    "Head Chef": frozenset({"kitchen.read", "kitchen.update", RECIPE_MANAGE, PREP_TIME_MANAGE}),
}
