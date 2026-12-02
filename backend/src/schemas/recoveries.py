from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from src.domain.contract import Parameters
from src.enums import RecoveryState, SignOutSource


class RangeCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    range: str = Field(min_length=1, max_length=24, pattern=r"^[A-Za-z0-9._-]+$")
    factor: float = Field(gt=0, le=10000, allow_inf_nan=False)


class MeterInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    key: str = Field(min_length=1, max_length=24, pattern=r"^[A-Za-z0-9._-]+$")
    observation_ids: list[str] | None = Field(default=None, max_length=5000)
    candidates: list[RangeCandidate] = Field(min_length=1, max_length=8)


class RecoveryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: UUID
    meters: list[MeterInput] = Field(min_length=1, max_length=4)
    parameters: Parameters = Parameters()


class FinalizeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    combination_index: int = Field(ge=0)


class SignOutInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lamps: list[str] | None = Field(default=None, max_length=5000)


class CombinationItem(BaseModel):
    index: int
    assignment: dict[str, str]
    factors: dict[str, float]
    eligible: bool
    metrics: dict[str, Any] | None = None
    review_ids: list[str] | None = None
    failure: str | None = None


class RecoveryItem(BaseModel):
    id: UUID
    dataset_id: UUID
    state: RecoveryState
    all_pass: bool
    eligible_lamps: list[str]
    combinations: list[CombinationItem]
    meters: list[dict[str, Any]]
    parameters: dict[str, Any]
    review_note: str | None
    reviewed_at: datetime | None
    finalized_combination: int | None
    recovered_dataset_id: UUID | None
    recovered_run_id: UUID | None
    created_at: datetime


class SignOutReceipt(BaseModel):
    id: UUID
    dataset_id: UUID
    lamp_id: str
    source: SignOutSource
    recovery_id: UUID | None
    run_id: UUID | None
    evidence: dict[str, Any]
    issued_by: str
    created_at: datetime


class SignOutBatch(BaseModel):
    recovery_id: UUID
    dataset_id: UUID
    issued: list[SignOutReceipt]
    already_issued: list[SignOutReceipt]


class HandoffIssue(BaseModel):
    run_id: UUID
    dataset_id: UUID
    recovered_dataset_id: UUID
    observations: int
    recheck_ids: list[str]
    issued: list[SignOutReceipt]
    already_issued: list[SignOutReceipt]
