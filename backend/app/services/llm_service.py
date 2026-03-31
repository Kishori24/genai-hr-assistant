import openai
import logging
from typing import List, Dict, Optional
from config import settings
from anthropic import Anthropic

logger = logging.getLogger(__name__)

class LLMService:
    """Service for interacting with LLM providers (OpenAI, Anthropic)"""
    
    def __init__(self):
        self.provider = settings.LLM_PROVIDER
        self.model = settings.LLM_MODEL
        
        if self.provider == "openai":
            openai.api_key = settings.OPENAI_API_KEY
        elif self.provider == "anthropic":
            self.client = Anthropic()
    
    async def generate_interview_questions(
        self,
        job_position: str,
        experience_level: int,
        num_questions: int = 5,
        question_type: str = "mixed",
    ) -> List[Dict]:
        """Generate interview questions using LLM"""
        
        prompt = f"""Generate {num_questions} interview questions for a {job_position} position.
        
Candidate Experience Level: {experience_level} years
Question Type: {question_type} (technical, behavioral, or mixed)

Requirements:
- Make questions appropriate for the experience level
- Ensure questions are clear and specific
- Include follow-up potential
- Format as JSON array with 'id', 'text', 'type', 'difficulty' fields

Return ONLY valid JSON array, no markdown formatting."""
        
        try:
            if self.provider == "openai":
                response = await self._openai_chat(prompt)
            elif self.provider == "anthropic":
                response = await self._anthropic_chat(prompt)
            else:
                response = await self._local_llm_chat(prompt)
            
            logger.info(f"Generated {num_questions} questions for {job_position}")
            return response
            
        except Exception as e:
            logger.error(f"Error generating questions: {str(e)}")
            raise
    
    async def evaluate_answer(
        self,
        question: str,
        answer: str,
        job_position: str,
        experience_level: int,
    ) -> Dict:
        """Evaluate a candidate's answer to an interview question"""
        
        prompt = f"""Evaluate the following interview answer:

Question: {question}
Answer: {answer}

Context:
- Position: {job_position}
- Experience Level: {experience_level} years

Provide evaluation in JSON format with:
- score (0-100)
- strengths (list)
- weaknesses (list)
- feedback (string)
- recommendation (hire/maybe/reject)

Return ONLY valid JSON, no markdown formatting."""
        
        try:
            if self.provider == "openai":
                response = await self._openai_chat(prompt)
            elif self.provider == "anthropic":
                response = await self._anthropic_chat(prompt)
            else:
                response = await self._local_llm_chat(prompt)
            
            logger.info(f"Evaluated answer for {job_position}")
            return response
            
        except Exception as e:
            logger.error(f"Error evaluating answer: {str(e)}")
            raise
    
    async def generate_feedback(
        self,
        interview_data: Dict,
        scores: Dict,
    ) -> str:
        """Generate comprehensive interview feedback"""
        
        prompt = f"""Generate professional interview feedback based on:

Interview Data: {interview_data}
Scores: {scores}

Create constructive, specific feedback that:
- Highlights strengths
- Identifies areas for improvement
- Provides actionable recommendations
- Is respectful and professional

Return ONLY the feedback text."""
        
        try:
            if self.provider == "openai":
                response = await self._openai_chat(prompt, max_tokens=1000)
            elif self.provider == "anthropic":
                response = await self._anthropic_chat(prompt)
            else:
                response = await self._local_llm_chat(prompt)
            
            return response
            
        except Exception as e:
            logger.error(f"Error generating feedback: {str(e)}")
            raise
    
    async def _openai_chat(self, prompt: str, max_tokens: int = 500) -> Dict:
        """Call OpenAI API"""
        response = openai.ChatCompletion.create(
            model=self.model,
            messages=[
                {"role": "system", "content": "You are an expert HR interviewer and evaluator."},
                {"role": "user", "content": prompt}
            ],
            max_tokens=max_tokens,
            temperature=0.7,
        )
        return response.choices[0].message.content
    
    async def _anthropic_chat(self, prompt: str) -> Dict:
        """Call Anthropic API"""
        response = self.client.messages.create(
            model=self.model,
            max_tokens=1024,
            messages=[
                {"role": "user", "content": prompt}
            ]
        )
        return response.content[0].text
    
    async def _local_llm_chat(self, prompt: str) -> Dict:
        """Call local LLM (placeholder for Ollama or similar)"""
        # TODO: Implement local LLM integration
        logger.warning("Local LLM not yet implemented")
        raise NotImplementedError("Local LLM service not yet implemented")

# Singleton instance
llm_service = LLMService()
