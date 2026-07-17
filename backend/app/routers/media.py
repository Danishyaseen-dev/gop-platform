"""
Depot image upload. Manager+ only, with type/size/magic validation and safe
server-generated filenames. Files are served read-only from /uploads.
"""
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..models import Site, User
from ..security import can_write_site, require
from ..services.audit import record
from ..services.uploads import UploadError, remove, validate_and_store

router = APIRouter(prefix="/api/sites", tags=["media"])

MAX_BYTES = settings.MAX_UPLOAD_MB * 1024 * 1024


def image_url(site: Site) -> str | None:
    return f"/uploads/{site.image_path}" if site.image_path else None


@router.post("/{site_id}/image")
async def upload_image(
    site_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(require("manager")),
):
    site = db.get(Site, site_id)
    if not site:
        raise HTTPException(status_code=404, detail="Site not found")
    if not can_write_site(user, site_id):
        raise HTTPException(status_code=403, detail="You do not have write access to this site")

    # read with a hard cap so a huge upload can't exhaust memory
    data = await file.read(MAX_BYTES + 1)
    try:
        filename = validate_and_store(
            data, file.content_type, file.filename, site_id,
            settings.upload_path, MAX_BYTES,
        )
    except UploadError as e:
        raise HTTPException(status_code=422, detail=str(e))

    old = site.image_path
    site.image_path = filename
    db.commit()
    if old and old != filename:
        remove(old, settings.upload_path)

    record(db, user, "SITE_IMAGE_UPLOAD", "site", site.id, {"file": filename})
    return {"ok": True, "image": image_url(site)}


@router.delete("/{site_id}/image", status_code=204)
async def delete_image(
    site_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require("manager")),
):
    site = db.get(Site, site_id)
    if not site:
        raise HTTPException(status_code=404, detail="Site not found")
    if not can_write_site(user, site_id):
        raise HTTPException(status_code=403, detail="You do not have write access to this site")
    old = site.image_path
    site.image_path = None
    db.commit()
    remove(old, settings.upload_path)
    record(db, user, "SITE_IMAGE_DELETE", "site", site.id, {"file": old})
