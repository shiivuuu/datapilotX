import uuid
from enum import StrEnum
from typing import Protocol, TypeVar

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Mapped, Session

from app.db.models import WorkspaceMember
from app.security.audit import record_audit_event


class WorkspaceRole(StrEnum):
    OWNER = "Owner"
    ADMIN = "Admin"
    ANALYST = "Analyst"
    VIEWER = "Viewer"


class Permission(StrEnum):
    WORKSPACE_READ = "workspace:read"
    WORKSPACE_UPDATE = "workspace:update"
    WORKSPACE_DELETE = "workspace:delete"
    MEMBERS_MANAGE = "members:manage"
    AUDIT_READ = "audit:read"
    DATASET_READ = "dataset:read"
    DATASET_WRITE = "dataset:write"
    DATASET_DELETE = "dataset:delete"
    INVESTIGATION_READ = "investigation:read"
    INVESTIGATION_WRITE = "investigation:write"
    INVESTIGATION_DELETE = "investigation:delete"
    CLAIM_READ = "claim:read"
    CLAIM_WRITE = "claim:write"
    VERIFICATION_RUN = "verification:run"
    REPORT_READ = "report:read"
    REPORT_EXPORT = "report:export"


ROLE_PERMISSIONS: dict[WorkspaceRole, frozenset[Permission]] = {
    WorkspaceRole.OWNER: frozenset(Permission),
    WorkspaceRole.ADMIN: frozenset(
        {
            Permission.WORKSPACE_READ,
            Permission.WORKSPACE_UPDATE,
            Permission.MEMBERS_MANAGE,
            Permission.AUDIT_READ,
            Permission.DATASET_READ,
            Permission.DATASET_WRITE,
            Permission.DATASET_DELETE,
            Permission.INVESTIGATION_READ,
            Permission.INVESTIGATION_WRITE,
            Permission.INVESTIGATION_DELETE,
            Permission.CLAIM_READ,
            Permission.CLAIM_WRITE,
            Permission.VERIFICATION_RUN,
            Permission.REPORT_READ,
            Permission.REPORT_EXPORT,
        }
    ),
    WorkspaceRole.ANALYST: frozenset(
        {
            Permission.WORKSPACE_READ,
            Permission.DATASET_READ,
            Permission.DATASET_WRITE,
            Permission.INVESTIGATION_READ,
            Permission.INVESTIGATION_WRITE,
            Permission.CLAIM_READ,
            Permission.CLAIM_WRITE,
            Permission.VERIFICATION_RUN,
            Permission.REPORT_READ,
            Permission.REPORT_EXPORT,
        }
    ),
    WorkspaceRole.VIEWER: frozenset(
        {
            Permission.WORKSPACE_READ,
            Permission.DATASET_READ,
            Permission.INVESTIGATION_READ,
            Permission.CLAIM_READ,
            Permission.REPORT_READ,
        }
    ),
}


class HasWorkspaceId(Protocol):
    id: Mapped[uuid.UUID]
    workspace_id: Mapped[uuid.UUID]


ResourceT = TypeVar("ResourceT", bound=HasWorkspaceId)


def has_permission(role: str, permission: Permission) -> bool:
    try:
        parsed = WorkspaceRole(role)
    except ValueError:
        return False
    return permission in ROLE_PERMISSIONS[parsed]


def require_workspace_permission(
    db: Session,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    permission: Permission,
    *,
    correlation_id: str | None = None,
) -> WorkspaceMember:
    """Verify user membership in workspace and required RBAC permission."""
    membership = db.execute(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user_id,
        )
    ).scalar_one_or_none()

    if membership is None or not has_permission(membership.role, permission):
        record_audit_event(
            db,
            "authz.denied",
            actor_user_id=user_id,
            workspace_id=workspace_id,
            resource_type="workspace",
            resource_id=str(workspace_id),
            correlation_id=correlation_id,
            metadata={"required_permission": permission.value},
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to perform this action.",
        )
    return membership


def authorize_resource(
    db: Session,
    model_cls: type[ResourceT],
    resource_id: uuid.UUID,
    user_id: uuid.UUID,
    permission: Permission,
    *,
    correlation_id: str | None = None,
) -> tuple[ResourceT, WorkspaceMember]:
    """Load a resource by ID and authorize the user against its stored workspace_id."""
    resource = db.execute(
        select(model_cls).where(model_cls.id == resource_id)
    ).scalar_one_or_none()
    if resource is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Resource not found.",
        )

    membership = require_workspace_permission(
        db,
        resource.workspace_id,
        user_id,
        permission,
        correlation_id=correlation_id,
    )
    return resource, membership
