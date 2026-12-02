from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from src.cache import write_allowed
from src.enums import Role
from src.errors import Problem
from src.principal import current_user, require
from src.schemas.recoveries import HandoffIssue
from src.schemas.reviews import ReviewInput, ReviewItem
from src.services import exports, recoveries, reviews


router = APIRouter(prefix="/runs/{run_id}", tags=["Review and handoff"])


@router.get("/review", response_model=ReviewItem)
def read_review(run_id: UUID, _user=Depends(current_user)):
    return reviews.read(run_id)


@router.put("/review", response_model=ReviewItem)
def submit_review(run_id: UUID, data: ReviewInput, user=Depends(require(Role.REVIEWER))):
    return reviews.decide(run_id, user["id"], data)


@router.get("/release")
def release(run_id: UUID, _user=Depends(current_user)):
    return exports.publication(run_id)


@router.post("/issue", response_model=HandoffIssue)
def issue(run_id: UUID, user=Depends(require(Role.ANALYST))):
    """Issue the normal lamps of an approved range-recovered run, once per lamp."""
    if not write_allowed(f"signout:{user['id']}", 30):
        raise Problem(429, "signout_limited", "Sign-out quota reached.")
    return recoveries.issue_for_run(run_id, user["id"])


@router.get("/release.csv", response_class=Response)
def download(run_id: UUID, _user=Depends(current_user)):
    release = exports.publication(run_id)
    return Response(
        exports.render_csv(release), media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{release["resource"]}-{run_id}.csv"'},
    )


@router.get("/release/lamp-recheck-list")
def workflow_view(
    run_id: UUID,
    mode: Literal["all", "review", "routine"] = "all",
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    fields: Annotated[str | None, Query(max_length=280)] = None,
    group: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    _user=Depends(current_user),
):
    """Select a page from the approved business handoff."""
    return exports.grouped_view(run_id, mode, limit, offset, fields, group)
