"""Fails when the committed contract in docs/api/ drifts from the code (SCRUM-129)."""

import json

import pytest

from app.contract_export import CONTRACT_DIR, contract_files

GENERATED = contract_files()
REGENERATE = "Contract drift: run `python -m app.contract_export` in backend/ and commit docs/api/."


@pytest.mark.parametrize("name", sorted(GENERATED))
def test_committed_contract_matches_code(name: str) -> None:
    committed = CONTRACT_DIR / name

    assert committed.is_file(), REGENERATE
    assert json.loads(committed.read_text(encoding="utf-8")) == json.loads(GENERATED[name]), (
        REGENERATE
    )
