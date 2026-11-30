"""Known action keys. Unknown actions are never authorized by an owner wildcard."""

PAYROLL_READ = "staff.payroll.read"
# The pre-shift brief and its evidence, without the other owner reports (SCRUM-88).
BRIEF_READ = "brief.read"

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
PERMISSIONS = (
    SENSITIVE | OPERATIONAL | {SCHEDULE_MANAGE, RECIPE_MANAGE, PREP_TIME_MANAGE, BRIEF_READ}
)
DEFAULT_ROLES = {
    "Manager": OPERATIONAL | {SCHEDULE_MANAGE, RECIPE_MANAGE, BRIEF_READ},
    "Waiter": frozenset({"orders.read", "orders.create"}),
    "Cashier": frozenset({"orders.read", "orders.create"}),
    "Kitchen": frozenset({"kitchen.read", "kitchen.update", BRIEF_READ}),
    "Head Chef": frozenset(
        {"kitchen.read", "kitchen.update", RECIPE_MANAGE, PREP_TIME_MANAGE, BRIEF_READ}
    ),
}
