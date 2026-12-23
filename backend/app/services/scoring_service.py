import logging
import uuid
from typing import Dict

from app.models import Interview
from app.services.llm_service import llm_service
from sqlalchemy.orm import Session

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

        questions = interview.questions or []
        if not questions:
            return {
                "technical": 0,
                "communication": 0,
                "cultural_fit": 0,
                "overall": 0,
                "recommendation": "maybe",
            }

        # Evaluate each answer
        answer_map = {
            str(answer.get("question_id")): answer.get("text", "")
            for answer in interview.answers or []
        }
        counts = {"technical": 0, "behavioral": 0, "other": 0}
        for idx, question in enumerate(questions):
            question_id = (
                str(question.get("id", idx)) if isinstance(question, dict) else str(idx)
            )
            answer = answer_map.get(question_id)
            if not answer:
                continue

            evaluation = await llm_service.evaluate_answer(
                question=(
                    question.get("text", "")
                    if isinstance(question, dict)
                    else str(question)
                ),
                answer=answer,
                job_position=interview.job_title,
                experience_level=0,
            )
            score = float(evaluation.get("score", 50))
            question_type = (
                question.get("type", "other") if isinstance(question, dict) else "other"
            )
            if question_type == "technical":
                technical_score += score
                counts["technical"] += 1
            elif question_type == "behavioral":
                communication_score += score
                cultural_fit_score += score
                counts["behavioral"] += 1
            else:
                technical_score += score * 0.3
                communication_score += score * 0.4
                cultural_fit_score += score * 0.3
                counts["other"] += 1

        answered_count = sum(counts.values())
        if answered_count == 0:
            return {
                "technical": 0,
                "communication": 0,
                "cultural_fit": 0,
                "overall": 0,
                "recommendation": "maybe",
            }

        # Calculate averages
        technical_score = technical_score / answered_count
        communication_score = communication_score / answered_count
        cultural_fit_score = cultural_fit_score / answered_count

        # Calculate overall score
        overall_score = (
            technical_score * 0.4 + communication_score * 0.3 + cultural_fit_score * 0.3
        )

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

        interviews = (
            db.query(Interview)
            .filter(
                Interview.candidate_id == candidate_id,
                Interview.status == InterviewStatus.COMPLETED,
                Interview.overall_score != None,
            )
            .all()
        )

        if not interviews:
            return 0.0

        total_score = sum(int.overall_score for int in interviews)
        return total_score / len(interviews)
