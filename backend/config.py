from pydantic_settings import BaseSettings
from typing import List
import os

class Settings(BaseSettings):
    # Database
    DATABASE_URL: str = "postgresql://user:password@localhost:5432/genai_hr_db"
    DB_HOST: str = "localhost"
    DB_PORT: int = 5432
    DB_USER: str = "genai_user"
    DB_PASSWORD: str = "change_me"
    DB_NAME: str = "genai_hr_db"
    
    # LLM Configuration
    LLM_PROVIDER: str = "openai"
    LLM_MODEL: str = "gpt-4"
    OPENAI_API_KEY: str = ""
    ANTHROPIC_API_KEY: str = ""
    
    # JWT Configuration
    JWT_SECRET_KEY: str = "your-super-secret-jwt-key-change-in-production"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRATION_HOURS: int = 24
    
    # Server Configuration
    API_HOST: str = "0.0.0.0"
    API_PORT: int = 8000
    API_BASE_URL: str = "http://localhost:8000"
    ENVIRONMENT: str = "development"
    DEBUG: bool = True
    
    # CORS Configuration
    CORS_ORIGINS: List[str] = ["http://localhost:3000", "http://localhost:5173"]
    CORS_ALLOW_CREDENTIALS: bool = True
    CORS_ALLOW_METHODS: List[str] = ["*"]
    CORS_ALLOW_HEADERS: List[str] = ["*"]
    
    # Interview Configuration
    MAX_INTERVIEW_DURATION_MINUTES: int = 60
    MAX_QUESTIONS_PER_SESSION: int = 10
    MIN_QUESTION_LENGTH: int = 10
    MAX_QUESTION_LENGTH: int = 500
    
    # File Upload Configuration
    MAX_UPLOAD_SIZE_MB: int = 10
    ALLOWED_FILE_TYPES: List[str] = ["pdf", "doc", "docx", "txt"]
    UPLOAD_DIRECTORY: str = "./uploads"
    
    # Logging Configuration
    LOG_LEVEL: str = "INFO"
    LOG_FILE: str = "./logs/app.log"
    
    # Redis Configuration
    REDIS_URL: str = "redis://localhost:6379/0"
    
    # Email Configuration
    SMTP_SERVER: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    ADMIN_EMAIL: str = "admin@genai-hr.com"
    
    class Config:
        env_file = ".env"
        case_sensitive = True

settings = Settings()
