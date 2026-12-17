"""JSON endpoints, called by ntfy notification buttons."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.services import ValidationError, log_slot
from app.web import get_now, parse_slot, slot_key

router = APIRouter(prefix="/api")


class LogRequest(BaseModel):
    slot: str
    category_id: int
    note: str = ""


@router.post("/log")
def api_log(
    body: LogRequest,
    session: Annotated[Session, Depends(get_session)],
    now: Annotated[datetime, Depends(get_now)],
):
    try:
        entry = log_slot(
            session, parse_slot(body.slot), body.category_id, body.note, "notification", now
        )
    except ValidationError as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    return {"ok": True, "slot": slot_key(entry.slot_start), "category": entry.category.name}
