import logging
import uuid
from typing import List, Literal, Optional

from app.auth.dependencies import get_current_user_id
from app.models import Candidate, Interview
from app.services.interview_service import InterviewService
from app.services.llm_service import llm_service
from database import get_db
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

router = APIRouter(prefix="/api/v1/interviews", tags=["Interviews"])
logger = logging.getLogger(__name__)


class InterviewCreate(BaseModel):
    candidate_id: uuid.UUID
    job_position: str = Field(min_length=1, max_length=255)
    job_description: Optional[str] = None
    interview_type: Literal["technical", "behavioral", "mixed"] = "mixed"


class AnswerSubmission(BaseModel):
    question_id: str = Field(min_length=1, max_length=100)
    answer: str = Field(min_length=1, max_length=10000)


def _owned_interview(db: Session, interview_id: str, user_id: str) -> Interview:
    try:
        parsed_id = uuid.UUID(interview_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=404, detail="Interview not found")
    interview = InterviewService.get_interview(db, parsed_id)
    if not interview:
        raise HTTPException(status_code=404, detail="Interview not found")
    candidate = (
        db.query(Candidate).filter(Candidate.id == interview.candidate_id).first()
    )
    if not candidate or str(candidate.user_id) != user_id:
        raise HTTPException(status_code=404, detail="Interview not found")
    return interview


def _require_llm_configured() -> None:
    if not llm_service.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI interview features require a configured AI provider.",
        )


@router.post("/create", status_code=status.HTTP_201_CREATED)
async def create_interview(
    body: InterviewCreate,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    candidate = (
        db.query(Candidate)
        .filter(
            Candidate.id == body.candidate_id,
            Candidate.user_id == uuid.UUID(current_user_id),
        )
        .first()
    )
    if not candidate:
        raise HTTPException(status_code=404, detail="Candidate profile not found")
    interview = await InterviewService.create_interview(
        db=db,
        candidate_id=candidate.id,
        job_title=body.job_position,
        job_description=body.job_description,
        interview_type=body.interview_type,
    )
    return {
        "id": str(interview.id),
        "candidate_id": str(interview.candidate_id),
        "status": interview.status.value,
        "job_position": interview.job_title,
    }


@router.post("/{interview_id}/start", status_code=status.HTTP_200_OK)
async def start_interview(
    interview_id: str,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    _owned_interview(db, interview_id, current_user_id)
    _require_llm_configured()
    try:
        interview = await InterviewService.start_interview(db, uuid.UUID(interview_id))
    except Exception as exc:
        logger.exception("Could not start interview %s", interview_id)
        raise HTTPException(
            status_code=502, detail="Could not generate interview questions"
        ) from exc
    return {
        "id": str(interview.id),
        "status": interview.status.value,
        "questions": interview.questions,
        "message": f"Interview started with {len(interview.questions)} questions",
    }


@router.post("/{interview_id}/answer", status_code=status.HTTP_200_OK)
async def submit_answer(
    interview_id: str,
    body: AnswerSubmission,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    _owned_interview(db, interview_id, current_user_id)
    try:
        interview = await InterviewService.submit_answer(
            db=db,
            interview_id=uuid.UUID(interview_id),
            question_id=body.question_id,
            answer_text=body.answer,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "message": "Answer recorded successfully",
        "answered": len(interview.answers or []),
    }


@router.post("/{interview_id}/complete", status_code=status.HTTP_200_OK)
async def complete_interview(
    interview_id: str,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    existing = _owned_interview(db, interview_id, current_user_id)
    if existing.answers:
        _require_llm_configured()
    try:
        interview = await InterviewService.complete_interview(
            db, uuid.UUID(interview_id)
        )
    except Exception as exc:
        logger.exception("Could not complete interview %s", interview_id)
        raise HTTPException(
            status_code=502, detail="Could not score the interview"
        ) from exc
    return {
        "id": str(interview.id),
        "status": interview.status.value,
        "overall_score": interview.overall_score,
        "scores": interview.scores,
        "recommendation": (interview.scores or {}).get("recommendation"),
        "duration_minutes": interview.duration_minutes,
    }


@router.get("/candidate/{candidate_id}", response_model=List[dict])
async def get_candidate_interviews(
    candidate_id: str,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    try:
        parsed_candidate_id = uuid.UUID(candidate_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=404, detail="Candidate not found")
    candidate = (
        db.query(Candidate)
        .filter(
            Candidate.id == parsed_candidate_id,
            Candidate.user_id == uuid.UUID(current_user_id),
        )
        .first()
    )
    if not candidate:
        raise HTTPException(status_code=404, detail="Candidate not found")
    interviews = InterviewService.get_candidate_interviews(db, candidate.id)
    return [
        {
            "id": str(interview.id),
            "job_position": interview.job_title,
            "status": interview.status.value,
            "overall_score": interview.overall_score,
            "completed_at": interview.completed_at,
        }
        for interview in interviews
    ]


@router.get("/{interview_id}", status_code=status.HTTP_200_OK)
async def get_interview(
    interview_id: str,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user_id),
):
    interview = _owned_interview(db, interview_id, current_user_id)
    return {
        "id": str(interview.id),
        "candidate_id": str(interview.candidate_id),
        "job_position": interview.job_title,
        "status": interview.status.value,
        "questions": interview.questions,
        "answers": interview.answers,
        "scores": interview.scores,
        "overall_score": interview.overall_score,
        "recommendation": (interview.scores or {}).get("recommendation"),
    }
