import logging
import uuid
from datetime import datetime
from typing import List

from app.models import Candidate, Interview, InterviewStatus
from app.services.llm_service import llm_service
from app.services.scoring_service import ScoringService
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)
scoring_service = ScoringService()


class InterviewService:
    """Operations for interview sessions stored by the current data model."""

    @staticmethod
    async def create_interview(
        db: Session,
        candidate_id: uuid.UUID,
        job_title: str,
        job_description: str | None,
        interview_type: str,
    ) -> Interview:
        interview = Interview(
            candidate_id=candidate_id,
            job_title=job_title,
            job_description=job_description,
            interview_type=interview_type,
            status=InterviewStatus.SCHEDULED,
            questions=[],
            answers=[],
            scores={},
        )
        db.add(interview)
        db.commit()
        db.refresh(interview)
        logger.info("Created interview %s for candidate %s", interview.id, candidate_id)
        return interview

    @staticmethod
    async def start_interview(db: Session, interview_id: uuid.UUID) -> Interview:
        interview = db.query(Interview).filter(Interview.id == interview_id).first()
        if not interview:
            raise ValueError("Interview not found")
        candidate = (
            db.query(Candidate).filter(Candidate.id == interview.candidate_id).first()
        )
        if not candidate:
            raise ValueError("Candidate not found")
        questions = await llm_service.generate_interview_questions(
            job_position=interview.job_title,
            experience_level=candidate.experience_years,
            num_questions=5,
            question_type=interview.interview_type,
        )
        interview.questions = questions
        interview.status = InterviewStatus.IN_PROGRESS
        interview.started_at = datetime.utcnow()
        db.commit()
        db.refresh(interview)
        return interview

    @staticmethod
    async def submit_answer(
        db: Session,
        interview_id: uuid.UUID,
        question_id: str,
        answer_text: str,
    ) -> Interview:
        interview = db.query(Interview).filter(Interview.id == interview_id).first()
        if not interview:
            raise ValueError("Interview not found")
        if interview.status != InterviewStatus.IN_PROGRESS:
            raise ValueError("Interview is not in progress")
        question_ids = {
            str(question.get("id")) for question in interview.questions or []
        }
        if question_ids and question_id not in question_ids:
            raise ValueError("Question does not belong to this interview")

        answers = list(interview.answers or [])
        new_answer = {
            "question_id": question_id,
            "text": answer_text,
            "submitted_at": datetime.utcnow().isoformat(),
        }
        for index, answer in enumerate(answers):
            if answer.get("question_id") == question_id:
                answers[index] = new_answer
                break
        else:
            answers.append(new_answer)
        interview.answers = answers
        db.commit()
        db.refresh(interview)
        return interview

    @staticmethod
    async def complete_interview(db: Session, interview_id: uuid.UUID) -> Interview:
        interview = db.query(Interview).filter(Interview.id == interview_id).first()
        if not interview:
            raise ValueError("Interview not found")
        interview.completed_at = datetime.utcnow()
        interview.status = InterviewStatus.COMPLETED
        if interview.started_at:
            interview.duration_minutes = max(
                0,
                int(
                    (interview.completed_at - interview.started_at).total_seconds() / 60
                ),
            )
        interview.scores = await scoring_service.calculate_interview_scores(
            db, interview_id
        )
        interview.overall_score = interview.scores.get("overall", 0.0)
        db.commit()
        db.refresh(interview)
        return interview

    @staticmethod
    def get_interview(db: Session, interview_id: uuid.UUID) -> Interview | None:
        return db.query(Interview).filter(Interview.id == interview_id).first()

    @staticmethod
    def get_candidate_interviews(
        db: Session, candidate_id: uuid.UUID
    ) -> List[Interview]:
        return db.query(Interview).filter(Interview.candidate_id == candidate_id).all()
