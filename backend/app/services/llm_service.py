import json
import logging
from typing import Dict, List

from anthropic import AsyncAnthropic
from app.services.ai_providers import COMPATIBLE, compatible_client
from config import settings

logger = logging.getLogger(__name__)


def provider_error(exc: Exception) -> str:
    """Never put SDK messages, credentials or provider payloads in a response."""
    status = getattr(exc, "status_code", None)
    if status == 429:
        if any(
            word in str(exc).casefold()
            for word in ("credit", "billing", "insufficient_quota")
        ):
            return "AI provider credits are unavailable. Ask your administrator to check API billing."
        return "The AI provider rate limit was reached. Please retry later."
    if status in (401, 403):
        return "AI provider access was denied. Ask your administrator to check the provider key."
    if status == 404:
        return "The configured AI model is unavailable. Contact your administrator."
    return "The AI provider could not complete this request. Try again later."


class LLMService:
    """Shared chat and structured generation with no automatic provider fallback."""

    def __init__(self):
        self.provider = settings.LLM_PROVIDER.lower()
        self.model = (
            "openai/gpt-oss-20b" if self.provider == "groq" else settings.LLM_MODEL
        )
        self.openai_client = compatible_client(settings)
        self.anthropic_client = (
            AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
            if self.provider == "anthropic" and settings.ANTHROPIC_API_KEY
            else None
        )

    def is_configured(self) -> bool:
        if self.provider in COMPATIBLE:
            return self.openai_client is not None
        if self.provider == "anthropic":
            return self.anthropic_client is not None
        return False

    def missing_config_vars(self) -> List[str]:
        if self.provider in COMPATIBLE and not self.openai_client:
            return [COMPATIBLE[self.provider]]
        if self.provider == "anthropic" and not self.anthropic_client:
            return ["ANTHROPIC_API_KEY"]
        return [] if self.is_configured() else ["LLM_PROVIDER"]

    async def complete_json(
        self, system_prompt: str, user_prompt: str, max_tokens: int = 1200
    ) -> Dict:
        content = await self._chat(
            user_prompt, max_tokens=max_tokens, system_prompt=system_prompt
        )
        result = self._parse_json(content)
        if not isinstance(result, dict):
            raise ValueError("The AI provider did not return a JSON object")
        return result

    async def generate_interview_questions(
        self,
        job_position: str,
        experience_level: int,
        num_questions: int = 5,
        question_type: str = "mixed",
    ) -> List[Dict]:
        prompt = f"""Generate {num_questions} interview questions for a {job_position} position.
Candidate Experience Level: {experience_level} years
Question Type: {question_type} (technical, behavioral, or mixed)
Requirements: make questions clear, specific, appropriate for the experience level, and include follow-up potential.
Return only a JSON array with id, text, type, and difficulty fields."""
        content = await self._chat(prompt)
        result = self._parse_json(content)
        if not isinstance(result, list):
            raise ValueError(
                "The AI provider did not return a list of interview questions"
            )
        return result

    async def evaluate_answer(
        self,
        question: str,
        answer: str,
        job_position: str,
        experience_level: int,
    ) -> Dict:
        prompt = f"""Evaluate this interview answer.
Question: {question}
Answer: {answer}
Position: {job_position}
Experience: {experience_level} years
Return only a JSON object with score (0-100), strengths (list), weaknesses (list), feedback, and recommendation (hire/maybe/reject)."""
        result = self._parse_json(await self._chat(prompt))
        if not isinstance(result, dict):
            raise ValueError(
                "The AI provider did not return an answer evaluation object"
            )
        return result

    async def generate_feedback(self, interview_data: Dict, scores: Dict) -> str:
        prompt = f"""Write professional, constructive interview feedback with specific strengths, improvement areas, and actionable recommendations.
Interview Data: {interview_data}
Scores: {scores}
Return only the feedback text."""
        return await self._chat(prompt, max_tokens=1000)

    async def _chat(
        self,
        prompt: str,
        max_tokens: int = 500,
        system_prompt: str = "You are an expert HR interviewer and evaluator.",
    ) -> str:
        if self.provider in COMPATIBLE:
            if not self.openai_client:
                raise RuntimeError("The selected AI provider is not configured")
            response = await self.openai_client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": prompt},
                ],
                max_tokens=max_tokens,
                **(
                    {
                        "reasoning_effort": "low",
                        "extra_body": {"reasoning_format": "hidden"},
                    }
                    if self.provider == "groq"
                    else {"temperature": 0.2}
                ),
            )
            return response.choices[0].message.content or ""

        if self.provider == "anthropic":
            if not self.anthropic_client:
                raise RuntimeError("ANTHROPIC_API_KEY is not configured")
            response = await self.anthropic_client.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=system_prompt,
                messages=[{"role": "user", "content": prompt}],
            )
            return response.content[0].text

        raise NotImplementedError("Unsupported AI provider")

    @staticmethod
    def _parse_json(content: str):
        text = content.strip()
        if text.startswith("```"):
            text = text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            starts = [index for index in (text.find("["), text.find("{")) if index >= 0]
            ends = [text.rfind("]"), text.rfind("}")]
            if starts and max(ends) > min(starts):
                return json.loads(text[min(starts) : max(ends) + 1])
            raise


llm_service = LLMService()
