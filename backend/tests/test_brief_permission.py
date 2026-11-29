"""The brief.read grant migration (SCRUM-88) against migrated PostgreSQL. Synthetic data."""

import uuid

from sqlalchemy import create_engine, text

from alembic import command
from tests.conftest import alembic_config, reset_test_schema

ROLES = {
    "Kitchen": ["kitchen.read", "kitchen.update"],
    "Head Chef": [
        "kitchen.read",
        "kitchen.update",
        "kitchen.prep_time.manage",
        "menu.recipes.manage",
    ],
    "Manager": ["orders.read", "staff.schedule.manage"],
    "Supervisor": ["orders.read", "reports.read"],  # made by an owner, reads reports
    "Waiter": ["orders.create", "orders.read"],
}


def _permissions(engine) -> dict[str, list[str]]:
    with engine.connect() as connection:
        return {
            name: sorted(permissions)
            for name, permissions in connection.execute(
                text("SELECT name, permissions FROM staff_roles")
            )
        }


def test_existing_kitchen_manager_and_report_roles_get_the_brief(database_url):
    config = alembic_config(database_url)
    engine = create_engine(database_url)
    restaurant = uuid.uuid4()
    try:
        reset_test_schema(engine)
        command.upgrade(config, "0038")
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO restaurants (id, name, menu_currency)"
                    " VALUES (:id, 'Synthetic restaurant', 'USD')"
                ),
                {"id": restaurant},
            )
            for name, permissions in ROLES.items():
                connection.execute(
                    text(
                        "INSERT INTO staff_roles (restaurant_id, name, permissions)"
                        " VALUES (:restaurant, :name, CAST(:permissions AS varchar[]))"
                    ),
                    {"restaurant": restaurant, "name": name, "permissions": permissions},
                )

        command.upgrade(config, "0039")

        granted = _permissions(engine)
        assert {name for name, keys in granted.items() if "brief.read" in keys} == {
            "Kitchen",
            "Head Chef",
            "Manager",
            "Supervisor",
        }
        assert granted["Waiter"] == sorted(ROLES["Waiter"])

        command.downgrade(config, "0038")
        after = _permissions(engine)
        assert not any("brief.read" in keys for keys in after.values())
        assert "menu.recipes.manage" in after["Head Chef"]  # #87's grant is kept
        assert "kitchen.prep_time.manage" in after["Head Chef"]  # and #92's
    finally:
        reset_test_schema(engine)
        command.upgrade(config, "head")
        engine.dispose()
