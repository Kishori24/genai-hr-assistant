# GenAI HR Assistant - API Documentation

## Base URL
\`https://api.genai-hr.com/api/v1\`

## Authentication

All endpoints (except register/login) require JWT bearer token:

\`\`\`bash
Authorization: Bearer <access_token>
\`\`\`

## Endpoints

### Authentication

#### Register
\`\`\`
POST /auth/register
Content-Type: application/json

{
  "email": "user@example.com",
  "full_name": "John Doe",
  "password": "secure_password_123",
  "role": "candidate"
}

Response: 201 Created
{
  "id": "uuid",
  "email": "user@example.com",
  "full_name": "John Doe",
  "role": "candidate",
  "is_active": true,
  "created_at": "2026-03-31T00:00:00Z"
}
\`\`\`

#### Login
\`\`\`
POST /auth/login
Content-Type: application/json

{
  "email": "user@example.com",
  "password": "secure_password_123"
}

Response: 200 OK
{
  "access_token": "eyJ...",
  "refresh_token": "eyJ...",
  "token_type": "bearer",
  "expires_in": 86400,
  "user": {
    "id": "uuid",
    "email": "user@example.com",
    "full_name": "John Doe",
    "role": "candidate"
  }
}
\`\`\`

### Candidates

#### Create Profile
\`\`\`
POST /candidates/profile
Authorization: Bearer <token>
Content-Type: application/json

{
  "phone_number": "9876543210",
  "skills": ["Python", "FastAPI"],
  "experience_years": 5,
  "education": "B.Tech Computer Science",
  "location": "New York",
  "bio": "Experienced developer",
  "github_url": "https://github.com/username",
  "linkedin_url": "https://linkedin.com/in/username",
  "portfolio_url": "https://portfolio.com"
}

Response: 201 Created
{...candidate object...}
\`\`\`

#### Get Profile
\`\`\`
GET /candidates/profile/{candidate_id}

Response: 200 OK
{...candidate object...}
\`\`\`

#### Update Profile
\`\`\`
PUT /candidates/profile/{candidate_id}
Authorization: Bearer <token>
Content-Type: application/json

{...fields to update...}

Response: 200 OK
{...updated candidate object...}
\`\``\``

### Interviews

#### Create Interview
\`\`\`
POST /interviews/create
Authorization: Bearer <token>
Content-Type: application/json

{
  "candidate_id": "uuid",
  "job_position": "Senior Developer",
  "interview_type": "technical"
}

Response: 201 Created
{
  "id": "uuid",
  "candidate_id": "uuid",
  "status": "scheduled",
  "job_position": "Senior Developer"
}
\`\``\``

#### Start Interview
\`\`\`
POST /interviews/{interview_id}/start
Authorization: Bearer <token>

Response: 200 OK
{
  "id": "uuid",
  "status": "in_progress",
  "questions": [
    {
      "id": "q1",
      "text": "Tell us about...",
      "type": "behavioral",
      "difficulty": "medium"
    }
  ]
}
\`\``\``

#### Submit Answer
\`\`\`
POST /interviews/{interview_id}/answer
Authorization: Bearer <token>
Content-Type: application/json

{
  "question_id": "q1",
  "answer": "Detailed answer text..."
}

Response: 200 OK
{
  "message": "Answer recorded successfully"
}
\`\``\``

#### Complete Interview
\`\`\`
POST /interviews/{interview_id}/complete
Authorization: Bearer <token>

Response: 200 OK
{
  "id": "uuid",
  "status": "completed",
  "overall_score": 85.5,
  "technical_score": 88.0,
  "communication_score": 82.0,
  "cultural_fit_score": 85.0,
  "recommendation": "hire",
  "duration_minutes": 45
}
\`\``\``

## Error Responses

### 400 Bad Request
\`\`\`json
{
  "detail": "Invalid request data"
}
\`\``\``

### 401 Unauthorized
\`\`\`json
{
  "detail": "Invalid token"
}
\`\``\``

### 404 Not Found
\`\`\`json
{
  "detail": "Resource not found"
}
\`\``\``

### 500 Internal Server Error
\`\``\``json
{
  "detail": "Internal server error"
}
\`\``\``

## Rate Limiting

- 100 requests per minute per user
- 1000 requests per hour per IP

## Webhook Events

Available webhook events:
- \`interview.created\`
- \`interview.started\`
- \`interview.completed\`
- \`candidate.registered\`
