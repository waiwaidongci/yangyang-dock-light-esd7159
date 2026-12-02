from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from src.cache import write_allowed
from src.enums import Role
from src.errors import Problem
from src.principal import current_user, require
from src.schemas.recoveries import (FinalizeInput, RecoveryInput, RecoveryItem, SignOutBatch,
                                    SignOutInput, SignOutReceipt)
from src.schemas.reviews import ReviewInput
from src.services import recoveries


router = APIRouter(tags=["Range recovery"])


@router.post("/range-recoveries", response_model=RecoveryItem, status_code=201)
def create(data: RecoveryInput, user=Depends(require(Role.ANALYST))):
    if not write_allowed(f"recovery:{user['id']}", 12):
        raise Problem(429, "recovery_limited", "Recovery quota reached.")
    return recoveries.create(data, user["id"])


@router.get("/range-recoveries", response_model=list[RecoveryItem])
def list_recoveries(
    dataset_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return recoveries.list_recoveries(dataset_id, limit, offset)


@router.get("/range-recoveries/{recovery_id}", response_model=RecoveryItem)
def detail(recovery_id: UUID, _user=Depends(current_user)):
    return recoveries.detail(recovery_id)


@router.put("/range-recoveries/{recovery_id}/review", response_model=RecoveryItem)
def review(recovery_id: UUID, data: ReviewInput, user=Depends(require(Role.REVIEWER))):
    return recoveries.review(recovery_id, user["id"], data)


@router.post("/range-recoveries/{recovery_id}/sign-outs", response_model=SignOutBatch)
def sign_out(recovery_id: UUID, data: SignOutInput, user=Depends(require(Role.ANALYST))):
    if not write_allowed(f"signout:{user['id']}", 30):
        raise Problem(429, "signout_limited", "Sign-out quota reached.")
    return recoveries.sign_out(recovery_id, user["id"], data)


@router.get("/range-recoveries/{recovery_id}/sign-outs", response_model=list[SignOutReceipt])
def list_sign_outs(
    recovery_id: UUID,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return recoveries.list_sign_outs(recovery_id, limit, offset)


@router.post("/range-recoveries/{recovery_id}/finalize", response_model=RecoveryItem)
def finalize(recovery_id: UUID, data: FinalizeInput, user=Depends(require(Role.REVIEWER))):
    return recoveries.finalize(recovery_id, user["id"], data)


@router.get("/sign-outs/{signout_id}", response_model=SignOutReceipt)
def receipt(signout_id: UUID, _user=Depends(current_user)):
    return recoveries.receipt(signout_id)
