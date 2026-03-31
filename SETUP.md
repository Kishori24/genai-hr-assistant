# GenAI HR Assistant - Setup Guide

## Prerequisites

- Python 3.11+
- PostgreSQL 15+
- Docker & Docker Compose (optional)
- OpenAI API Key or Anthropic API Key

## Local Development Setup

### 1. Clone Repository
\`\`\`bash
git clone https://github.com/Kishori24/GenAI-HR-Assistant.git
cd GenAI-HR-Assistant
\`\`\`

### 2. Create Virtual Environment
\`\`\`bash
python -m venv venv
source venv/bin/activate  # On Windows: venv\\Scripts\\activate
\`\`\`

### 3. Install Dependencies
\`\`\`bash
pip install -r backend/requirements.txt
\`\`\`

### 4. Configure Environment
\`\`\`bash
cp backend/.env.example backend/.env
# Edit backend/.env with your configuration
\`\`\`

### 5. Initialize Database
\`\`\`bash
# Create PostgreSQL database
createdb genai_hr_db

# Run migrations (if using Alembic)
alembic upgrade head
\`\`\`

### 6. Start Development Server
\`\`\`bash
cd backend
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
\`\`\`

Visit http://localhost:8000/docs for Swagger UI

## Docker Setup

### 1. Build and Start Containers
\`\`\`bash
docker-compose up -d
\`\`\`

### 2. Verify Services
\`\`\`bash
# Check backend
curl http://localhost:8000/health

# Check database
psql -h localhost -U genai_user -d genai_hr_db
\`\`\`

### 3. View Logs
\`\`\`bash
docker-compose logs -f backend
\`\`\`

### 4. Stop Containers
\`\`\`bash
docker-compose down
\`\`\`

## Testing

### Run All Tests
\`\`\`bash
pytest backend/tests/ -v
\`\`\`

### Run With Coverage
\`\`\`bash
pytest backend/tests/ --cov=app --cov-report=html
\`\`\`

### Run Specific Test
\`\`\`bash
pytest backend/tests/test_auth.py -v
\`\`\`

## Database Migrations (Alembic)

### Create Migration
\`\`\`bash
alembic revision --autogenerate -m "Add new table"
\`\`\`

### Apply Migrations
\`\`\`bash
alembic upgrade head
\`\`\`

### Rollback
\`\`\`bash
alembic downgrade -1
\`\`\`

## Available Make Commands

\`\`\`bash
make help              # Show all commands
make install           # Install dependencies
make dev               # Run dev server
make test              # Run tests
make lint              # Run linting
make format            # Format code
make docker-up         # Start Docker
make docker-down       # Stop Docker
make db-reset          # Reset database
\`\`\`

## API Documentation

- **Swagger UI**: http://localhost:8000/docs
- **ReDoc**: http://localhost:8000/redoc

## Deployment

### Production Build
\`\`\`bash
docker build -f backend/Dockerfile -t genai-hr-backend:latest .
\`\`\`

### Push to Registry
\`\`\`bash
docker tag genai-hr-backend:latest your-registry/genai-hr-backend:latest
docker push your-registry/genai-hr-backend:latest
\`\`\`

## Troubleshooting

### Database Connection Error
- Verify PostgreSQL is running
- Check DATABASE_URL in .env
- Ensure database exists: `createdb genai_hr_db`

### Port Already in Use
\`\`\`bash
# Change port in .env or command line
uvicorn app.main:app --port 8001
\`\`\`

### API Key Issues
- Verify OPENAI_API_KEY in .env
- Test with: `python -c "import openai; print(openai.__version__)"`

### Docker Issues
\`\`\`bash
# Rebuild images
docker-compose build --no-cache

# Remove all containers
docker-compose down -v
\`\`\`

## Contributing

1. Create feature branch: \`git checkout -b feature/your-feature\`
2. Commit changes: \`git commit -m 'Add feature'\`
3. Push to branch: \`git push origin feature/your-feature\`
4. Open Pull Request

## Support

For issues and questions, please open a GitHub issue.
