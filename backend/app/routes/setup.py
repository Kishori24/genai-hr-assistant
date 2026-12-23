"""Tenant operating preferences. These fields never hold connector credentials."""

from datetime import time
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.models.organization import Organization
from app.routes.employee_context import employee_context, employee_write
from app.routes.organizations import ADMIN_ROLES, STAFF_ROLES, _record_audit
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

router = APIRouter(
    prefix="/api/v1/organizations/{org_id}/setup", tags=["Organization setup"]
)
Label = Annotated[str, Field(min_length=1, max_length=120, pattern=r"^[^\x00-\x1f]+$")]
Clock = Annotated[str, Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")]


class OperatingSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    revision: StrictInt = Field(ge=0)
    headquarters: Label
    offices: list[Label] = Field(max_length=50)
    countries: list[Label] = Field(min_length=1, max_length=100)
    timezone: Label
    currency: str = Field(pattern="^[A-Z]{3}$")
    fiscal_start_month: StrictInt = Field(ge=1, le=12)
    working_days: list[Annotated[StrictInt, Field(ge=0, le=6)]] = Field(
        min_length=1, max_length=7
    )
    opens: Clock
    closes: Clock

    @model_validator(mode="after")
    def validate_calendar(self):
        try:
            ZoneInfo(self.timezone)
        except (ValueError, ZoneInfoNotFoundError, OSError) as exc:
            raise ValueError("Choose an IANA time zone.") from exc
        if time.fromisoformat(self.opens) >= time.fromisoformat(self.closes):
            raise ValueError("Business hours must end after opening on the same day.")
        if len(set(self.working_days)) != len(self.working_days):
            raise ValueError("Duplicate working day.")
        self.working_days.sort()
        return self


def _admin(ctx):
    db, m = ctx
    if m.role not in ADMIN_ROLES:
        raise HTTPException(
            403, "Only an owner or administrator can configure the organization."
        )
    return db, m, db.get(Organization, m.organization_id)


class HRProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    revision: StrictInt = Field(ge=0)
    designation: Label
    specialty: Label
    region: Label
    experience_years: StrictInt = Field(ge=0, le=80)
    responsibilities: str = Field(min_length=1, max_length=1200, pattern=r"^[^\x00]+$")


def _profile(member):
    if member.role not in STAFF_ROLES:
        raise HTTPException(403, "An HR, administrator or owner role is required.")
    return {
        k: v
        for k, v in (member.hr_profile or {"revision": 0}).items()
        if k in HRProfile.model_fields
    } or {"revision": 0}


@router.get("/hr-profile")
def read_profile(ctx=Depends(employee_context)):
    return _profile(ctx[1])


@router.put("/hr-profile")
def save_profile(body: HRProfile, ctx=Depends(employee_write)):
    db, member = ctx
    if _profile(member)["revision"] != body.revision:
        raise HTTPException(409, "Profile changed. Reload before editing.")
    saved = {**body.model_dump(), "revision": body.revision + 1}
    member.hr_profile = {**(member.hr_profile or {}), **saved}
    _record_audit(
        db,
        member.organization_id,
        member.user_id,
        "hr_profile.saved",
        "membership",
        str(member.id),
        {"revision": saved["revision"]},
    )
    db.commit()
    return saved


@router.get("")
def read_setup(ctx=Depends(employee_context)):
    _, _, org = _admin(ctx)
    return {
        k: v
        for k, v in (org.operating_settings or {}).items()
        if k in OperatingSettings.model_fields
    } or {"revision": 0}


@router.post("")
def configure(body: OperatingSettings, ctx=Depends(employee_write)):
    db, m, org = _admin(ctx)
    current = org.operating_settings or {"revision": 0}
    if current.get("revision", 0) != body.revision:
        raise HTTPException(409, "Settings changed. Reload before editing.")
    result = {**body.model_dump(), "revision": body.revision + 1}
    org.operating_settings = {**current, **result}
    _record_audit(
        db,
        org.id,
        m.user_id,
        "organization.configured",
        "organization",
        str(org.id),
        {"revision": result["revision"]},
    )
    db.commit()
    return result
