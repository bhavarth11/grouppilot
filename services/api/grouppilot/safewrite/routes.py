"""HTTP routes for changes: preview, approve, execute."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..contracts.change import ApprovalToken, Preview
from ..core.db import get_session
from .approve import NotApprovable, approve
from .execute import ExecutionBlocked, execute
from .preview import preview

router = APIRouter(prefix="/changes", tags=["changes"])


class ApproveIn(BaseModel):
    approver: str = "agent"


class ExecuteIn(BaseModel):
    token: str


@router.get("/{change_id}", response_model=Preview)
def get_preview(change_id: str, s: Session = Depends(get_session)) -> Preview:
    try:
        return preview(s, change_id)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


@router.post("/{change_id}/approve", response_model=ApprovalToken)
def post_approve(change_id: str, body: ApproveIn, s: Session = Depends(get_session)) -> ApprovalToken:
    try:
        return approve(s, change_id, body.approver)
    except NotApprovable as e:
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


@router.post("/{change_id}/execute")
def post_execute(change_id: str, body: ExecuteIn, s: Session = Depends(get_session)) -> dict:
    try:
        return execute(s, change_id, body.token)
    except ExecutionBlocked as e:
        raise HTTPException(409, str(e)) from e
    except NotImplementedError as e:
        raise HTTPException(501, str(e)) from e
