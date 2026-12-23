import logging
import uuid
from typing import List, Optional

from app.database import get_db
from app.models import Candidate, CandidateMatch, JobDescription
from app.services.llm_service import get_llm_provider
from app.services.matching_service import MatchingService
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)
router = APIRouter()


class JobDescriptionCreate(BaseModel):
    title: str
    company: Optional[str] = None
    description: str
    required_skills: List[str]
    nice_to_have_skills: Optional[List[str]] = []
    required_experience_years: Optional[float] = 0


@router.post("/create-jd")
async def create_job_description(
    jd: JobDescriptionCreate, db: Session = Depends(get_db)
):
    try:
        job_desc = JobDescription(
            id=uuid.uuid4(),
            title=jd.title,
            company=jd.company,
            description=jd.description,
            required_skills=jd.required_skills,
            nice_to_have_skills=jd.nice_to_have_skills or [],
            required_experience_years=jd.required_experience_years,
        )

        db.add(job_desc)
        db.commit()
        db.refresh(job_desc)

        logger.info(f"Created JD: {job_desc.title}")

        return {
            "jd_id": str(job_desc.id),
            "message": "Job description created",
            "jd": {
                "id": str(job_desc.id),
                "title": job_desc.title,
                "company": job_desc.company,
                "required_skills": job_desc.required_skills,
            },
        }
    except Exception as e:
        logger.error(f"Error: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/job-descriptions")
async def list_job_descriptions(
    skip: int = 0, limit: int = 10, db: Session = Depends(get_db)
):
    try:
        total = db.query(JobDescription).count()
        jds = db.query(JobDescription).offset(skip).limit(limit).all()

        return {
            "total": total,
            "skip": skip,
            "limit": limit,
            "job_descriptions": [
                {
                    "id": str(j.id),
                    "title": j.title,
                    "company": j.company,
                    "required_skills": j.required_skills,
                    "created_at": j.created_at.isoformat(),
                }
                for j in jds
            ],
        }
    except Exception as e:
        logger.error(f"Error: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/match/{candidate_id}/{jd_id}")
async def match_candidate(candidate_id: str, jd_id: str, db: Session = Depends(get_db)):
    try:
        candidate = db.query(Candidate).filter(Candidate.id == candidate_id).first()
        job_desc = db.query(JobDescription).filter(JobDescription.id == jd_id).first()

        if not candidate or not job_desc:
            raise HTTPException(status_code=404, detail="Not found")

        matching_service = MatchingService()

        vector_score = matching_service.calculate_vector_similarity(
            candidate.extracted_text or "", job_desc.description
        )
        skill_score = matching_service.calculate_skill_match(
            candidate.technical_skills or [], job_desc.required_skills
        )
        experience_score = matching_service.calculate_experience_match(
            candidate.total_experience_years or 0,
            job_desc.required_experience_years or 0,
        )
        final_score = matching_service.calculate_final_score(
            vector_score, skill_score, experience_score
        )

        llm = get_llm_provider()
        analysis = llm.score_candidate(
            {
                "name": candidate.name,
                "email": candidate.email,
                "technical_skills": candidate.technical_skills,
            },
            {
                "title": job_desc.title,
                "description": job_desc.description,
                "required_skills": job_desc.required_skills,
            },
        )

        missing_skills = matching_service.get_missing_skills(
            candidate.technical_skills or [], job_desc.required_skills
        )

        match = (
            db.query(CandidateMatch)
            .filter(
                CandidateMatch.candidate_id == candidate_id,
                CandidateMatch.jd_id == jd_id,
            )
            .first()
        )

        if not match:
            match = CandidateMatch(id=uuid.uuid4())
            match.candidate_id = candidate_id
            match.jd_id = jd_id

        match.matching_score = final_score
        match.vector_score = vector_score
        match.skill_score = skill_score
        match.experience_score = experience_score
        match.strengths = analysis.get("strengths")
        match.weaknesses = analysis.get("weaknesses")
        match.missing_skills = missing_skills

        db.add(match)
        db.commit()

        return {
            "candidate_id": str(candidate.id),
            "jd_id": str(job_desc.id),
            "matching_score": final_score,
            "vector_score": round(vector_score, 2),
            "skill_score": round(skill_score, 2),
            "experience_score": round(experience_score, 2),
            "strengths": match.strengths,
            "weaknesses": match.weaknesses,
            "missing_skills": missing_skills,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/rank/{jd_id}")
async def rank_candidates(jd_id: str, db: Session = Depends(get_db)):
    try:
        job_desc = db.query(JobDescription).filter(JobDescription.id == jd_id).first()
        if not job_desc:
            raise HTTPException(status_code=404, detail="Not found")

        matches = (
            db.query(CandidateMatch)
            .filter(CandidateMatch.jd_id == jd_id)
            .order_by(CandidateMatch.matching_score.desc())
            .all()
        )

        rankings = []
        for match in matches:
            candidate = match.candidate
            rankings.append(
                {
                    "rank": len(rankings) + 1,
                    "candidate_id": str(candidate.id),
                    "name": candidate.name,
                    "email": candidate.email,
                    "matching_score": match.matching_score,
                }
            )

        return {
            "jd_id": str(job_desc.id),
            "jd_title": job_desc.title,
            "total_candidates": len(rankings),
            "rankings": rankings,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))
