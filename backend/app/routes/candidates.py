import logging
import uuid
from typing import List

from app.auth.dependencies import get_current_user_id
from app.models import Candidate
from app.schemas.candidate import CandidateCreate, CandidateResponse, CandidateUpdate
from database import get_db
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

router = APIRouter(prefix="/api/v1/candidates", tags=["Candidates"])
logger = logging.getLogger(__name__)


def _get_owned_candidate(db: Session, candidate_id: str, user_id: str) -> Candidate:
    try:
        candidate_uuid = uuid.UUID(candidate_id)
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Candidate not found"
        )

    candidate = db.query(Candidate).filter(Candidate.id == candidate_uuid).first()
    if not candidate:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Candidate not found"
        )
    if str(candidate.user_id) != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized"
        )
    return candidate


def _create_candidate(
    candidate_data: CandidateCreate, db: Session, user_id: str
) -> Candidate:
    user_uuid = uuid.UUID(user_id)
    existing = db.query(Candidate).filter(Candidate.user_id == user_uuid).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Profile already exists"
        )

    candidate = Candidate(user_id=user_uuid, **candidate_data.model_dump(mode="json"))
    db.add(candidate)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Profile already exists"
        ) from exc
    db.refresh(candidate)
    logger.info("Candidate profile created for user %s", user_id)
    return candidate


@router.post(
    "/profile", response_model=CandidateResponse, status_code=status.HTTP_201_CREATED
)
async def create_candidate_profile(
    candidate_data: CandidateCreate,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    """Create the signed-in user's candidate profile."""
    return _create_candidate(candidate_data, db, current_user_id)


@router.get("/profile/me", response_model=CandidateResponse)
async def get_my_candidate_profile(
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    candidate = (
        db.query(Candidate)
        .filter(Candidate.user_id == uuid.UUID(current_user_id))
        .first()
    )
    if not candidate:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Candidate profile not found"
        )
    return candidate


@router.put("/profile/me", response_model=CandidateResponse)
async def update_my_candidate_profile(
    candidate_data: CandidateUpdate,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    candidate = (
        db.query(Candidate)
        .filter(Candidate.user_id == uuid.UUID(current_user_id))
        .first()
    )
    if not candidate:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Candidate profile not found"
        )
    for field, value in candidate_data.model_dump(
        mode="json", exclude_unset=True
    ).items():
        setattr(candidate, field, value)
    db.commit()
    db.refresh(candidate)
    return candidate


@router.get("/profile/{candidate_id}", response_model=CandidateResponse)
async def get_candidate(
    candidate_id: str,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    return _get_owned_candidate(db, candidate_id, current_user_id)


@router.put("/profile/{candidate_id}", response_model=CandidateResponse)
async def update_candidate(
    candidate_id: str,
    candidate_data: CandidateUpdate,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    candidate = _get_owned_candidate(db, candidate_id, current_user_id)
    for field, value in candidate_data.model_dump(
        mode="json", exclude_unset=True
    ).items():
        setattr(candidate, field, value)
    db.commit()
    db.refresh(candidate)
    return candidate


@router.get("/", response_model=List[CandidateResponse])
async def list_candidates(
    db: Session = Depends(get_db),
    skip: int = 0,
    limit: int = 10,
    current_user_id: str = Depends(get_current_user_id),
):
    """Return only the signed-in user's profile."""
    candidates = db.query(Candidate).filter(
        Candidate.user_id == uuid.UUID(current_user_id)
    )
    return candidates.offset(max(skip, 0)).limit(min(max(limit, 1), 100)).all()


@router.delete("/{candidate_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_candidate(
    candidate_id: str,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    candidate = _get_owned_candidate(db, candidate_id, current_user_id)
    db.delete(candidate)
    db.commit()
