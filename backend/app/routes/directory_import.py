"""Create-only employee imports. No invitations, credentials or permissions."""

import csv
import hmac
import io
import json
import time

from app.models.organization import Employee
from app.routes.employee_context import employee_write
from app.routes.organizations import ADMIN_ROLES, _record_audit
from config import settings
from fastapi import APIRouter, Depends, HTTPException
from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    TypeAdapter,
    ValidationError,
)
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError

router = APIRouter(prefix="/api/v1/organizations/{org_id}/directory-import")
LIMITS = dict(
    email=255,
    full_name=255,
    employee_code=40,
    department=100,
    job_title=120,
    location=160,
)
EMAIL = TypeAdapter(EmailStr)


class Batch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = Field(min_length=1, max_length=200000)
    mapping: dict[str, str] = Field(default_factory=dict, max_length=6)


class Approval(Batch):
    expires: int
    signature: str = Field(pattern="^[a-f0-9]{64}$")


def inspect_batch(body, db, actor):
    if actor.role not in ADMIN_ROLES:
        raise HTTPException(
            403, "Only organization administrators may import employees."
        )
    try:
        reader = csv.reader(
            io.StringIO(body.source.lstrip("\ufeff"), newline=""), strict=True
        )
        headers = [h.strip() for h in next(reader, [])]
        if (
            not 2 <= len(headers) <= 50
            or len(set(headers)) != len(headers)
            or not all(headers)
        ):
            raise HTTPException(422, "Provide 2–50 unique, named CSV columns.")
        if not body.mapping:
            return {"columns": headers, "fields": list(LIMITS)}
        mapping = body.mapping
        if (
            not {"email", "full_name"} <= mapping.keys() <= LIMITS.keys()
            or len(set(mapping.values())) != len(mapping)
            or not set(mapping.values()) <= set(headers)
        ):
            raise HTTPException(422, "Map name and email. Use each column only once.")
        rows, emails, codes = [], set(), set()
        for n, cells in enumerate(reader, 2):
            if not cells:
                continue
            if len(rows) >= 200 or len(cells) != len(headers):
                raise HTTPException(
                    422,
                    f"Record {n} exceeds 200 employees or has the wrong column count.",
                )
            values = dict(zip(headers, cells))
            row = {
                key: values[col].strip()
                for key, col in mapping.items()
                if values[col].strip()
            }
            if not row.get("full_name") or any(
                len(v) > LIMITS[k]
                or not v.isprintable()
                or v.startswith(("=", "+", "-", "@"))
                for k, v in row.items()
            ):
                raise HTTPException(
                    422, f"Check the name, length and characters in record {n}."
                )
            try:
                email = EMAIL.validate_python(row.get("email", "")).lower()
            except ValidationError:
                raise HTTPException(422, f"Invalid email in record {n}.")
            if email != row["email"].lower() or len(email) > 255:
                raise HTTPException(422, f"Use a plain email address in record {n}.")
            row["email"] = email
            code = row.get("employee_code", "").lower()
            if email in emails or (code and code in codes):
                raise HTTPException(
                    409, f"Duplicate email or employee code in record {n}."
                )
            emails.add(email)
            if code:
                codes.add(code)
            rows.append(row)
    except csv.Error:
        raise HTTPException(422, "Invalid CSV quoting or field length.")
    if not rows:
        raise HTTPException(422, "No employees to import.")
    existing = (
        db.query(Employee.id)
        .filter(
            Employee.organization_id == actor.organization_id,
            or_(
                func.lower(Employee.email).in_(emails),
                func.lower(Employee.employee_code).in_(codes),
            ),
        )
        .first()
    )
    if existing:
        raise HTTPException(
            409, "An email or employee code already exists. No records were changed."
        )
    return {"rows": rows}


def signature(actor, rows, expires):
    payload = json.dumps(
        [
            "directory-import",
            str(actor.organization_id),
            str(actor.user_id),
            rows,
            expires,
        ],
        sort_keys=True,
    ).encode()
    return hmac.new(settings.JWT_SECRET_KEY.encode(), payload, "sha256").hexdigest()


@router.post("/preview")
def preview(body: Batch, ctx=Depends(employee_write)):
    result = inspect_batch(body, *ctx)
    if "rows" in result:
        result["expires"] = int(time.time()) + 600
        result["signature"] = signature(ctx[1], result["rows"], result["expires"])
    return result


@router.post("/confirm")
def confirm(body: Approval, ctx=Depends(employee_write)):
    db, actor = ctx
    rows = inspect_batch(body, db, actor).get("rows")
    if (
        not rows
        or body.expires <= time.time()
        or not hmac.compare_digest(body.signature, signature(actor, rows, body.expires))
    ):
        raise HTTPException(409, "Preview expired or changed. Review the import again.")
    db.add_all(Employee(organization_id=actor.organization_id, **row) for row in rows)
    _record_audit(
        db,
        actor.organization_id,
        actor.user_id,
        "directory.import",
        "employee",
        metadata={"created": len(rows)},
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Directory changed. Review the import again.")
    return {"created": len(rows)}
