import logging
import uuid
from datetime import datetime
from typing import List, Dict, Optional
from sqlalchemy.orm import Session
from app.models import Interview, Candidate, InterviewStatus
from app.services.llm_service import llm_service
from app.services.scoring_service import ScoringService

logger = logging.getLogger(__name__)
scoring_service = ScoringService()

class InterviewService:
    """Service for managing interview workflows"""
    
    @staticmethod
    async def create_interview(
        db: Session,
        candidate_id: uuid.UUID,
        interviewer_id: uuid.UUID,
        job_position: str,
        interview_type: str,
    ) -> Interview:
        """Create a new interview session"""
        
        interview = Interview(
            candidate_id=candidate_id,
            interviewer_id=interviewer_id,
            job_position=job_position,
            interview_type=interview_type,
            status=InterviewStatus.SCHEDULED,
        )
        
        db.add(interview)
        db.commit()
        db.refresh(interview)
        
        logger.info(f"Created interview {interview.id} for candidate {candidate_id}")
        return interview
    
    @staticmethod
    async def start_interview(
        db: Session,
        interview_id: uuid.UUID,
        num_questions: int = 5,
    ) -> Interview:
        """Start an interview and generate initial questions"""
        
        interview = db.query(Interview).filter(Interview.id == interview_id).first()
        if not interview:
            raise ValueError(f"Interview {interview_id} not found")
        
        # Get candidate experience level
        candidate = db.query(Candidate).filter(
            Candidate.id == interview.candidate_id
        ).first()
        
        # Generate questions
        questions = await llm_service.generate_interview_questions(
            job_position=interview.job_position,
            experience_level=candidate.experience_years,
            num_questions=num_questions,
            question_type=interview.interview_type,
        )
        
        interview.questions = questions
        interview.status = InterviewStatus.IN_PROGRESS
        interview.started_at = datetime.utcnow()
        
        db.commit()
        db.refresh(interview)
        
        logger.info(f"Started interview {interview_id} with {num_questions} questions")
        return interview
    
    @staticmethod
    async def submit_answer(
        db: Session,
        interview_id: uuid.UUID,
        question_id: str,
        answer_text: str,
    ) -> Interview:
        """Submit an answer to an interview question"""
        
        interview = db.query(Interview).filter(Interview.id == interview_id).first()
        if not interview:
            raise ValueError(f"Interview {interview_id} not found")
        
        # Add answer to answers list
        answer_record = {
            "question_id": question_id,
            "text": answer_text,
            "submitted_at": datetime.utcnow().isoformat(),
        }
        
        if not interview.answers:
            interview.answers = []
        interview.answers.append(answer_record)
        
        db.commit()
        db.refresh(interview)
        
        logger.info(f"Recorded answer for question {question_id} in interview {interview_id}")
        return interview
    
    @staticmethod
    async def complete_interview(
        db: Session,
        interview_id: uuid.UUID,
    ) -> Interview:
        """Complete an interview and calculate scores"""
        
        interview = db.query(Interview).filter(Interview.id == interview_id).first()
        if not interview:
            raise ValueError(f"Interview {interview_id} not found")
        
        interview.completed_at = datetime.utcnow()
        interview.status = InterviewStatus.COMPLETED
        
        if interview.started_at and interview.completed_at:
            duration = (interview.completed_at - interview.started_at).total_seconds() / 60
            interview.duration_minutes = int(duration)
        
        # Calculate scores
        scores = await scoring_service.calculate_interview_scores(db, interview_id)
        interview.technical_score = scores.get("technical")
        interview.communication_score = scores.get("communication")
        interview.cultural_fit_score = scores.get("cultural_fit")
        interview.overall_score = scores.get("overall")
        interview.recommendation = scores.get("recommendation")
        
        db.commit()
        db.refresh(interview)
        
        logger.info(f"Completed interview {interview_id} with score {interview.overall_score}")
        return interview
    
    @staticmethod
    async def cancel_interview(
        db: Session,
        interview_id: uuid.UUID,
        reason: str = None,
    ) -> Interview:
        """Cancel an interview"""
        
        interview = db.query(Interview).filter(Interview.id == interview_id).first()
        if not interview:
            raise ValueError(f"Interview {interview_id} not found")
        
        interview.status = InterviewStatus.CANCELLED
        interview.interviewer_notes = reason or "Interview cancelled"
        
        db.commit()
        db.refresh(interview)
        
        logger.info(f"Cancelled interview {interview_id}")
        return interview
    
    @staticmethod
    def get_interview(db: Session, interview_id: uuid.UUID) -> Interview:
        """Retrieve interview details"""
        return db.query(Interview).filter(Interview.id == interview_id).first()
    
    @staticmethod
    def get_candidate_interviews(db: Session, candidate_id: uuid.UUID) -> List[Interview]:
        """Get all interviews for a candidate"""
        return db.query(Interview).filter(Interview.candidate_id == candidate_id).all()
