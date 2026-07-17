import json

from sqlalchemy.orm import Session

from ..models import AuditLog, User


def record(db: Session, actor: User | None, action: str, entity: str, entity_id, detail: dict) -> None:
    """Write an audit entry. Never raises — auditing must not break a request."""
    try:
        db.add(AuditLog(
            action=action,
            entity=entity,
            entity_id=str(entity_id),
            detail=json.dumps(detail, default=str)[:4000],
            actor=(actor.email if actor else "system"),
        ))
        db.commit()
    except Exception:
        db.rollback()
