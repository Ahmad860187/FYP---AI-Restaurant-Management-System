"""Shared request-scoped database dependency for the HTTP adapters."""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.db import get_session

DatabaseSession = Annotated[Session, Depends(get_session)]
