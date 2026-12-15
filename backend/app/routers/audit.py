from fastapi import APIRouter

from app.deps import AdminUser, Pagination, ReadDb
from app.routers.responses import errors
from app.schemas.audit import AuditLogOut
from app.schemas.common import Page
from app.services import audit as audit_service

router = APIRouter(tags=["Insights & Notifications"])


@router.get(
    "/audit-logs",
    response_model=Page[AuditLogOut],
    summary="Read the audit log (admin)",
    description=(
        "Newest first. Read-only: the API has no way to edit or delete audit entries. "
        "Filter by action, entity type, entity id or actor."
    ),
    responses=errors(401, 403, 422),
)
def list_audit_logs(
    _admin: AdminUser,
    db: ReadDb,
    paging: Pagination,
    action: str | None = None,
    entity_type: str | None = None,
    entity_id: int | None = None,
    actor_id: int | None = None,
) -> Page[AuditLogOut]:
    items, total = audit_service.list_entries(
        db, paging.page, paging.page_size, action, entity_type, entity_id, actor_id
    )
    return Page[AuditLogOut](
        items=[AuditLogOut.model_validate(e) for e in items],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )
