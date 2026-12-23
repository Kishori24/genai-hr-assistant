from app.auth import dependencies as access
from fastapi import APIRouter, Depends, HTTPException

from .activity import router as activity_router
from .applications import (
    careers_applications_router,
    my_applications_router,
    org_applications_router,
)
from .assignments import router as assignments_router
from .attendance import router as attendance_router
from .auth import router as auth_router
from .candidates import router as candidates_router
from .directory_import import router as directory_import_router
from .governance import router as governance_router
from .grievances import router as grievances_router
from .helpdesk import router as helpdesk_router
from .interviews import router as interviews_router
from .job_interviews import router as job_interviews_router
from .jobs import careers_router, org_jobs_router
from .leave import router as leave_router
from .meetings import router as meetings_router
from .offers import router as offers_router
from .onboarding import router as onboarding_router
from .org_ops import announcements_router, departments_router
from .organizations import invite_router as invitations_router
from .organizations import org_router as organizations_router
from .payroll import router as payroll_router
from .reporting import router as reporting_router
from .setup import router as setup_router
from .shifts import router as shifts_router
from .talent import router as talent_router
from .vault import router as vault_router
from .workspace import router as workspace_router

api_router = APIRouter()


def retired_personal_workflows():
    if access.internal_only():
        raise HTTPException(
            410, "Candidate self-service is unavailable. Contact the hiring team."
        )


api_router.include_router(auth_router)
api_router.include_router(
    candidates_router, dependencies=[Depends(retired_personal_workflows)]
)
api_router.include_router(
    interviews_router, dependencies=[Depends(retired_personal_workflows)]
)
api_router.include_router(workspace_router)
api_router.include_router(organizations_router)
api_router.include_router(invitations_router)
api_router.include_router(org_jobs_router)
api_router.include_router(careers_router)
api_router.include_router(
    careers_applications_router, dependencies=[Depends(retired_personal_workflows)]
)
api_router.include_router(
    my_applications_router, dependencies=[Depends(retired_personal_workflows)]
)
api_router.include_router(org_applications_router)
api_router.include_router(job_interviews_router)
api_router.include_router(leave_router)
api_router.include_router(attendance_router)
api_router.include_router(helpdesk_router)
api_router.include_router(activity_router)
api_router.include_router(setup_router)
api_router.include_router(offers_router)
api_router.include_router(assignments_router)
api_router.include_router(payroll_router)
api_router.include_router(directory_import_router)
api_router.include_router(reporting_router)
api_router.include_router(shifts_router)
api_router.include_router(meetings_router)
api_router.include_router(grievances_router)
api_router.include_router(vault_router)
api_router.include_router(onboarding_router)
api_router.include_router(announcements_router)
api_router.include_router(departments_router)
api_router.include_router(governance_router)

api_router.include_router(talent_router)

__all__ = ["api_router"]
