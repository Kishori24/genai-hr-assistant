import logging
from typing import Dict
import uuid
from sqlalchemy.orm import Session
from app.models import Interview
from app.services.llm_service import llm_service

logger = logging.getLogger(__name__)

class ScoringService:
    """Service for scoring and evaluating interview performance"""
    
    @staticmethod
    async def calculate_interview_scores(db: Session, interview_id: uuid.UUID) -> Dict:
        """Calculate comprehensive interview scores"""
        
        interview = db.query(Interview).filter(Interview.id == interview_id).first()
        if not interview:
            raise ValueError(f"Interview {interview_id} not found")
        
        technical_score = 0.0
        communication_score = 0.0
        cultural_fit_score = 0.0
        
        total_questions = len(interview.questions) if interview.questions else 0
        if total_questions == 0:
            return {
                "technical": 0,
                "communication": 0,
                "cultural_fit": 0,
                "overall": 0,
                "recommendation": "maybe",
            }
        
        # Evaluate each answer
        for idx, question in enumerate(interview.questions):
            if idx < len(interview.answers):
                answer = interview.answers[idx]["text"]
                
                evaluation = await llm_service.evaluate_answer(
                    question=question.get("text", ""),
                    answer=answer,
                    job_position=interview.job_position,
                    experience_level=0,
                )
                
                score = evaluation.get("score", 50)
                
                # Categorize score based on question type
                if question.get("type") == "technical":
                    technical_score += score
                elif question.get("type") == "behavioral":
                    communication_score += score
                    cultural_fit_score += score
                else:
                    technical_score += score * 0.3
                    communication_score += score * 0.4
                    cultural_fit_score += score * 0.3
        
        # Calculate averages
        technical_score = technical_score / total_questions if total_questions > 0 else 0
        communication_score = communication_score / total_questions if total_questions > 0 else 0
        cultural_fit_score = cultural_fit_score / total_questions if total_questions > 0 else 0
        
        # Calculate overall score
        overall_score = (technical_score * 0.4 + communication_score * 0.3 + cultural_fit_score * 0.3)
        
        # Determine recommendation
        if overall_score >= 80:
            recommendation = "hire"
        elif overall_score >= 60:
            recommendation = "maybe"
        else:
            recommendation = "reject"
        
        logger.info(f"Interview {interview_id} scored: {overall_score:.1f}")
        
        return {
            "technical": round(technical_score, 2),
            "communication": round(communication_score, 2),
            "cultural_fit": round(cultural_fit_score, 2),
            "overall": round(overall_score, 2),
            "recommendation": recommendation,
        }
    
    @staticmethod
    def get_candidate_average_score(db: Session, candidate_id: uuid.UUID) -> float:
        """Calculate average score across all completed interviews"""
        from app.models import Interview, InterviewStatus
        
        interviews = db.query(Interview).filter(
            Interview.candidate_id == candidate_id,
            Interview.status == InterviewStatus.COMPLETED,
            Interview.overall_score != None,
        ).all()
        
        if not interviews:
            return 0.0
        
        total_score = sum(int.overall_score for int in interviews)
        return total_score / len(interviews)
