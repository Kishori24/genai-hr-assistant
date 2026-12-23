"""Secure tenant-isolated HR document vault with magic-byte checks, SHA-256 verification, and visibility RBAC."""

import hashlib
import io
import logging
import os
import re
import shutil
import tempfile
import zipfile
from datetime import timezone
from pathlib import Path
from uuid import UUID, uuid4

from app.models.organization import Employee
from app.models.vault import DOC_CATEGORIES, DOC_VISIBILITIES, HrDocument
from app.routes.employee_context import (
    active_employee,
    employee_context,
    employee_write,
)
from app.routes.organizations import STAFF_ROLES, _record_audit
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse

router = APIRouter(
    prefix="/api/v1/organizations/{org_id}/documents", tags=["Document Vault"]
)
logger = logging.getLogger(__name__)

MAX_BYTES = 10 * 1024 * 1024  # 10 MB
STREAM_CHUNK = 64 * 1024


def _is_valid_docx(data: bytes) -> bool:
    if not data.startswith(b"PK\x03\x04"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = set(zf.namelist())
            return "[Content_Types].xml" in names and "word/document.xml" in names
    except (zipfile.BadZipFile, OSError):
        return False


def _is_valid_utf8_text(data: bytes) -> bool:
    if b"\x00" in data[:16384]:
        return False
    try:
        data[:16384].decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


_ALLOWED_TYPES = {
    ".pdf": ("application/pdf", lambda b: b.startswith(b"%PDF-")),
    ".png": ("image/png", lambda b: b.startswith(b"\x89PNG\r\n\x1a\n")),
    ".jpg": ("image/jpeg", lambda b: b.startswith(b"\xff\xd8\xff")),
    ".jpeg": ("image/jpeg", lambda b: b.startswith(b"\xff\xd8\xff")),
    ".webp": (
        "image/webp",
        lambda b: len(b) >= 12 and b[:4] == b"RIFF" and b[8:12] == b"WEBP",
    ),
    ".docx": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        _is_valid_docx,
    ),
    ".txt": ("text/plain", _is_valid_utf8_text),
    ".csv": ("text/csv", _is_valid_utf8_text),
}


def _vault_root() -> Path:
    configured = os.environ.get("DOCUMENT_VAULT_DIR")
    root = (
        Path(configured)
        if configured
        else (Path(__file__).resolve().parents[2] / ".orgix_vault")
    )
    root.mkdir(parents=True, exist_ok=True)
    return root.resolve()


def _safe_path(org_id: UUID, storage_key: str) -> Path:
    root = _vault_root()
    target = (root / str(org_id) / storage_key).resolve()
    if not target.is_relative_to(root / str(org_id)):
        raise HTTPException(400, "Invalid storage path.")
    return target


def delete_org_vault_files(org_ids: list[UUID]) -> None:
    """Remove physical vault directories for permanently deleted organizations."""
    if not org_ids:
        return
    root = _vault_root()
    for oid in org_ids:
        target = (root / str(oid)).resolve()
        if target.is_relative_to(root) and target != root and target.exists():
            try:
                shutil.rmtree(target)
            except OSError:
                logger.exception(
                    "Failed to remove vault directory for deleted org %s", oid
                )


def _safe_filename(raw: str | None) -> str:
    base = Path(raw or "document.bin").name
    cleaned = re.sub(r"[^A-Za-z0-9._\- ]+", "_", base).strip(" ._")
    return (cleaned or "document")[:200]


def _can_view(row: HrDocument, my_emp_id: UUID, is_staff: bool) -> bool:
    if is_staff:
        return True
    if row.visibility == "all_employees":
        return True
    if row.visibility == "employee_self" and row.owner_employee_id == my_emp_id:
        return True
    return False


def _serialize(row: HrDocument, owner_name: str | None) -> dict:
    return {
        "id": row.id,
        "title": row.title,
        "category": row.category,
        "visibility": row.visibility,
        "owner_employee_id": row.owner_employee_id,
        "owner_name": owner_name,
        "original_filename": row.original_filename,
        "mime_type": row.mime_type,
        "size_bytes": row.size_bytes,
        "sha256_hash": row.sha256_hash,
        "created_at": row.created_at.replace(tzinfo=timezone.utc),
    }


def _audit(db, member, row: HrDocument, action: str):
    db.flush()
    _record_audit(
        db,
        member.organization_id,
        member.user_id,
        f"document.{action}",
        "hr_document",
        str(row.id),
        {
            "category": row.category,
            "visibility": row.visibility,
            "size_bytes": row.size_bytes,
            "sha256_prefix": row.sha256_hash[:12],
        },
    )


@router.get("")
def list_documents(category: str | None = None, ctx=Depends(employee_context)):
    db, member = ctx
    org = member.organization_id
    my_emp = active_employee(db, org, member.user_id)
    is_staff = member.role in STAFF_ROLES

    query = db.query(HrDocument).filter(HrDocument.organization_id == org)
    if category:
        if category not in DOC_CATEGORIES:
            raise HTTPException(422, "Unknown document category.")
        query = query.filter(HrDocument.category == category)
    rows = query.order_by(HrDocument.created_at.desc(), HrDocument.id).all()
    visible = [r for r in rows if _can_view(r, my_emp.id, is_staff)]

    owner_ids = [r.owner_employee_id for r in visible if r.owner_employee_id]
    owner_names = (
        {
            eid: name
            for eid, name in db.query(Employee.id, Employee.full_name)
            .filter(Employee.organization_id == org, Employee.id.in_(owner_ids))
            .all()
        }
        if owner_ids
        else {}
    )
    people = (
        [
            {"id": e.id, "name": e.full_name}
            for e in db.query(Employee)
            .filter_by(organization_id=org, status="active")
            .order_by(Employee.full_name)
            .all()
        ]
        if is_staff
        else []
    )
    return {
        "staff": is_staff,
        "categories": list(DOC_CATEGORIES),
        "visibilities": list(DOC_VISIBILITIES),
        "people": people,
        "items": [_serialize(r, owner_names.get(r.owner_employee_id)) for r in visible],
    }


@router.post("", status_code=201)
async def upload_document(
    title: str = Form(..., min_length=2, max_length=160),
    category: str = Form("other"),
    visibility: str = Form("hr_only"),
    owner_employee_id: str | None = Form(None),
    file: UploadFile = File(...),
    ctx=Depends(employee_write),
):
    db, member = ctx
    if member.role not in STAFF_ROLES:
        raise HTTPException(403, "HR staff access required to upload vault documents.")
    org = member.organization_id

    clean_title = title.strip()
    if len(clean_title) < 2:
        raise HTTPException(422, "Document title must be at least 2 characters.")
    if category not in DOC_CATEGORIES:
        raise HTTPException(422, "Unsupported document category.")
    if visibility not in DOC_VISIBILITIES:
        raise HTTPException(422, "Unsupported visibility scope.")

    parsed_owner: UUID | None = None
    owner_name: str | None = None
    if owner_employee_id and owner_employee_id.strip():
        try:
            parsed_owner = UUID(owner_employee_id.strip())
        except ValueError as exc:
            raise HTTPException(422, "Invalid owner_employee_id.") from exc
        emp = (
            db.query(Employee)
            .filter_by(organization_id=org, id=parsed_owner, status="active")
            .first()
        )
        if not emp:
            raise HTTPException(404, "Active employee not found.")
        owner_name = emp.full_name
    if visibility == "employee_self" and parsed_owner is None:
        raise HTTPException(
            422, "Select an owning employee for employee_self documents."
        )

    safe_orig = _safe_filename(file.filename)
    ext = Path(safe_orig).suffix.lower()
    if ext not in _ALLOWED_TYPES:
        raise HTTPException(
            415,
            f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(_ALLOWED_TYPES))}.",
        )
    canonical_mime, validator = _ALLOWED_TYPES[ext]

    content = await file.read(MAX_BYTES + 1)
    if not content:
        raise HTTPException(422, "Uploaded file is empty.")
    if len(content) > MAX_BYTES:
        raise HTTPException(413, "File exceeds 10 MB limit.")
    if not validator(content):
        raise HTTPException(415, "File contents do not match declared file extension.")

    digest = hashlib.sha256(content).hexdigest()
    storage_key = f"{uuid4().hex}{ext}"
    # Preserve explicitly provisioned disk installations. Ephemeral deployments
    # keep bytes and metadata together in their persistent database.
    dest = (
        _safe_path(org, storage_key) if os.environ.get("DOCUMENT_VAULT_DIR") else None
    )

    # Atomic staged write: write temp file in destination directory, fsync, then replace.
    tmp_path: Path | None = None
    committed = False
    try:
        if dest is not None:
            dest.parent.mkdir(parents=True, exist_ok=True)
            fd, raw_tmp = tempfile.mkstemp(
                prefix=".upload_", suffix=ext, dir=str(dest.parent)
            )
            tmp_path = Path(raw_tmp)
            with os.fdopen(fd, "wb") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, dest)
            tmp_path = None

        row = HrDocument(
            organization_id=org,
            owner_employee_id=parsed_owner,
            uploaded_by_user_id=member.user_id,
            title=clean_title,
            category=category,
            visibility=visibility,
            original_filename=safe_orig,
            storage_key=storage_key if dest is not None else "db-" + storage_key,
            payload=content if dest is None else None,
            mime_type=canonical_mime,
            size_bytes=len(content),
            sha256_hash=digest,
        )
        db.add(row)
        _audit(db, member, row, "uploaded")
        # Materialize response payload before commit so post-commit refresh cannot unlink committed data.
        db.flush()
        payload = _serialize(row, owner_name)
        db.commit()
        committed = True
    except Exception:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        if not committed and dest is not None:
            dest.unlink(missing_ok=True)
        raise

    return payload


@router.get("/{doc_id}/download")
def download_document(doc_id: UUID, ctx=Depends(employee_context)):
    db, member = ctx
    org = member.organization_id
    my_emp = active_employee(db, org, member.user_id)
    row = db.query(HrDocument).filter_by(organization_id=org, id=doc_id).first()
    if not row or not _can_view(row, my_emp.id, member.role in STAFF_ROLES):
        raise HTTPException(404, "Document not found.")

    try:
        if row.storage_key.startswith("db-"):
            data = row.payload
            if data is None:
                raise FileNotFoundError()
            fh = io.BytesIO(data)
        else:
            fh = _safe_path(org, row.storage_key).open("rb")
    except FileNotFoundError as exc:
        raise HTTPException(
            404, "Document payload missing on storage backend."
        ) from exc

    hasher = hashlib.sha256()
    try:
        while True:
            chunk = fh.read(STREAM_CHUNK)
            if not chunk:
                break
            hasher.update(chunk)
        if hasher.hexdigest() != row.sha256_hash:
            fh.close()
            raise HTTPException(500, "Document integrity verification failed.")
        fh.seek(0)
    except Exception:
        fh.close()
        raise

    _audit(db, member, row, "downloaded")
    db.commit()

    def _iter_and_close():
        try:
            while True:
                data = fh.read(STREAM_CHUNK)
                if not data:
                    break
                yield data
        finally:
            fh.close()

    return StreamingResponse(
        _iter_and_close(),
        media_type=row.mime_type,
        headers={
            "Content-Disposition": f'attachment; filename="{row.original_filename}"',
            "Content-Length": str(row.size_bytes),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
            "X-Document-SHA256": row.sha256_hash,
        },
    )


@router.delete("/{doc_id}", status_code=204)
def delete_document(doc_id: UUID, ctx=Depends(employee_write)):
    db, member = ctx
    if member.role not in STAFF_ROLES:
        raise HTTPException(403, "HR staff access required to delete vault documents.")
    org = member.organization_id
    row = db.query(HrDocument).filter_by(organization_id=org, id=doc_id).first()
    if not row:
        raise HTTPException(404, "Document not found.")
    path = (
        None if row.storage_key.startswith("db-") else _safe_path(org, row.storage_key)
    )
    _audit(db, member, row, "deleted")
    db.delete(row)
    db.commit()
    try:
        if path is not None:
            path.unlink(missing_ok=True)
    except OSError:
        logger.exception("Failed to unlink vault payload %s after DB deletion", row.id)
