"""Public HTTP API contract models (SCRUM-129).

These Pydantic models are the source of truth for docs/api/openapi.json. They are
transport schemas only: not ORM models (SCRUM-128) and not the internal validator
types in app.order_validation (SCRUM-130).
"""
