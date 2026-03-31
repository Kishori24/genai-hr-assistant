from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing import List
import logging
import uuid

from database import get_db
from app.models import Candidate, User
from app.schemas.candidate import CandidateCreate, CandidateUpdate, CandidateResponse
from app.auth import decode_token

router = APIRouter(prefix="/api/v1/candidates", tags=["Candidates"])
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

@router.post("/profile", response_model=CandidateResponse, status_code=status.HTTP_201_CREATED)
async def create_candidate_profile(
    candidate_data: CandidateCreate,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user),
):
    """Create candidate profile"""
    # Check if profile exists
    existing = db.query(Candidate).filter(Candidate.user_id == current_user_id).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Profile already exists",
        )
    
    new_candidate = Candidate(
        user_id=uuid.UUID(current_user_id),
        phone_number=candidate_data.phone_number,
        skills=candidate_data.skills,
        experience_years=candidate_data.experience_years,
        education=candidate_data.education,
        location=candidate_data.location,
        bio=candidate_data.bio,
        github_url=candidate_data.github_url,
        linkedin_url=candidate_data.linkedin_url,
        portfolio_url=candidate_data.portfolio_url,
    )
    
    db.add(new_candidate)
    db.commit()
    db.refresh(new_candidate)
    
    logger.info(f"Candidate profile created: {current_user_id}")
    return new_candidate

@router.get("/profile/{candidate_id}", response_model=CandidateResponse)
async def get_candidate(
    candidate_id: str,
    db: Session = Depends(get_db),
):
    """Get candidate profile by ID"""
    candidate = db.query(Candidate).filter(Candidate.id == candidate_id).first()
    if not candidate:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate not found",
        )
    return candidate

@router.put("/profile/{candidate_id}", response_model=CandidateResponse)
async def update_candidate(
    candidate_id: str,
    candidate_data: CandidateUpdate,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user),
):
    """Update candidate profile"""
    candidate = db.query(Candidate).filter(Candidate.id == candidate_id).first()
    if not candidate:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate not found",
        )
    
    if str(candidate.user_id) != current_user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to update this profile",
        )
    
    # Update fields
    update_data = candidate_data.dict(exclude_unset=True)
    for field, value in update_data.items():
        if value is not None:
            setattr(candidate, field, value)
    
    db.commit()
    db.refresh(candidate)
    
    logger.info(f"Candidate profile updated: {candidate_id}")
    return candidate

@router.get("/", response_model=List[CandidateResponse])
async def list_candidates(
    db: Session = Depends(get_db),
    skip: int = 0,
    limit: int = 10,
):
    """List all candidates (paginated)"""
    candidates = db.query(Candidate).offset(skip).limit(limit).all()
    return candidates

@router.delete("/{candidate_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_candidate(
    candidate_id: str,
    db: Session = Depends(get_db),
    current_user_id: str = Depends(get_current_user),
):
    """Delete candidate profile"""
    candidate = db.query(Candidate).filter(Candidate.id == candidate_id).first()
    if not candidate:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate not found",
        )
    
    if str(candidate.user_id) != current_user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized",
        )
    
    db.delete(candidate)
    db.commit()
    
    logger.info(f"Candidate deleted: {candidate_id}")
    return None
