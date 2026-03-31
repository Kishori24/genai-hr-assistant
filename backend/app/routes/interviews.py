from fastapi import APIRouter, Depends, HTTPException, status, BackgroundTasks
from sqlalchemy.orm import Session
from typing import List
import logging
import uuid

from database import get_db
from app.models import Interview, Candidate
from app.services.interview_service import InterviewService
from app.services.scoring_service import ScoringService
from app.auth import decode_token

router = APIRouter(prefix="/api/v1/interviews", tags=["Interviews"])
logger = logging.getLogger(__name__)

def get_current_user(authorization: str = Depends(lambda: "")) -> str:
    """Get current user from token"""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Unauthorized")
    token = authorization.split(" ")[1]
    payload = decode_token(token)
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid token")
    return payload.get("sub")

@router.post("/create", status_code=status.HTTP_201_CREATED)
async def create_interview(
    body: dict,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user),
):
    """Create a new interview"""
    candidate_id = body.get("candidate_id")
    job_position = body.get("job_position")
    interview_type = body.get("interview_type", "mixed")
    
    if not candidate_id or not job_position:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing required fields",
        )
    
    try:
        interview = await InterviewService.create_interview(
            db=db,
            candidate_id=uuid.UUID(candidate_id),
            interviewer_id=uuid.UUID(current_user_id),
            job_position=job_position,
            interview_type=interview_type,
        )
        
        logger.info(f"Interview created: {interview.id}")
        
        return {
            "id": str(interview.id),
            "candidate_id": str(interview.candidate_id),
            "status": interview.status,
            "job_position": interview.job_position,
        }
    except Exception as e:
        logger.error(f"Error creating interview: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create interview",
        )

@router.post("/{interview_id}/start", status_code=status.HTTP_200_OK)
async def start_interview(
    interview_id: str,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user),
):
    """Start interview and generate questions"""
    try:
        interview = await InterviewService.start_interview(
            db=db,
            interview_id=uuid.UUID(interview_id),
        )
        
        return {
            "id": str(interview.id),
            "status": interview.status,
            "questions": interview.questions,
            "message": f"Interview started with {len(interview.questions)} questions",
        }
    except Exception as e:
        logger.error(f"Error starting interview: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to start interview",
        )

@router.post("/{interview_id}/answer", status_code=status.HTTP_200_OK)
async def submit_answer(
    interview_id: str,
    body: dict,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user),
):
    """Submit an answer to an interview question"""
    question_id = body.get("question_id")
    answer_text = body.get("answer")
    
    if not question_id or not answer_text:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing question_id or answer",
        )
    
    try:
        interview = await InterviewService.submit_answer(
            db=db,
            interview_id=uuid.UUID(interview_id),
            question_id=question_id,
            answer_text=answer_text,
        )
        
        return {"message": "Answer recorded successfully"}
    except Exception as e:
        logger.error(f"Error submitting answer: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to submit answer",
        )

@router.post("/{interview_id}/complete", status_code=status.HTTP_200_OK)
async def complete_interview(
    interview_id: str,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user),
):
    """Complete interview and calculate scores"""
    try:
        interview = await InterviewService.complete_interview(
            db=db,
            interview_id=uuid.UUID(interview_id),
        )
        
        return {
            "id": str(interview.id),
            "status": interview.status,
            "overall_score": interview.overall_score,
            "technical_score": interview.technical_score,
            "communication_score": interview.communication_score,
            "cultural_fit_score": interview.cultural_fit_score,
            "recommendation": interview.recommendation,
            "duration_minutes": interview.duration_minutes,
        }
    except Exception as e:
        logger.error(f"Error completing interview: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to complete interview",
        )

@router.get("/{interview_id}", status_code=status.HTTP_200_OK)
async def get_interview(
    interview_id: str,
    db: Session = Depends(get_db),
):
    """Get interview details"""
    interview = InterviewService.get_interview(
        db=db,
        interview_id=uuid.UUID(interview_id),
    )
    
    if not interview:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Interview not found",
        )
    
    return {
        "id": str(interview.id),
        "candidate_id": str(interview.candidate_id),
        "job_position": interview.job_position,
        "status": interview.status,
        "questions": interview.questions,
        "answers": interview.answers,
        "scores": {
            "technical": interview.technical_score,
            "communication": interview.communication_score,
            "cultural_fit": interview.cultural_fit_score,
            "overall": interview.overall_score,
        },
        "recommendation": interview.recommendation,
    }

@router.get("/candidate/{candidate_id}", response_model=List[dict])
async def get_candidate_interviews(
    candidate_id: str,
    db: Session = Depends(get_db),
):
    """Get all interviews for a candidate"""
    interviews = InterviewService.get_candidate_interviews(
        db=db,
        candidate_id=uuid.UUID(candidate_id),
    )
    
    return [
        {
            "id": str(int.id),
            "job_position": int.job_position,
            "status": int.status,
            "overall_score": int.overall_score,
            "completed_at": int.completed_at,
        }
        for int in interviews
    ]
