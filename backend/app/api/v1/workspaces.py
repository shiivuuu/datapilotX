import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.auth.schemas import MessageResponse
from app.auth.service import _slugify
from app.db.models import User, Workspace, WorkspaceMember
from app.db.session import get_db
from app.security.audit import record_audit_event
from app.workspaces.policies import (
    Permission,
    WorkspaceRole,
    require_workspace_permission,
)
from app.workspaces.schemas import (
    WorkspaceCreateRequest,
    WorkspaceMemberAddRequest,
    WorkspaceMemberResponse,
    WorkspaceResponse,
)

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


def _corr(request: Request) -> str | None:
    return getattr(request.state, "correlation_id", None)


@router.get("", response_model=list[WorkspaceResponse])
def list_workspaces(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[WorkspaceResponse]:
    rows = db.execute(
        select(Workspace, WorkspaceMember.role)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
        .where(WorkspaceMember.user_id == current_user.id)
    ).all()
    return [
        WorkspaceResponse(
            id=ws.id,
            name=ws.name,
            slug=ws.slug,
            owner_id=ws.owner_id,
            role=role,
            created_at=ws.created_at,
        )
        for ws, role in rows
    ]


@router.post("", response_model=WorkspaceResponse, status_code=status.HTTP_201_CREATED)
def create_workspace(
    payload: WorkspaceCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WorkspaceResponse:
    ws = Workspace(
        name=payload.name.strip(),
        slug=_slugify(payload.name),
        owner_id=current_user.id,
    )
    db.add(ws)
    db.flush()
    member = WorkspaceMember(
        workspace_id=ws.id, user_id=current_user.id, role=WorkspaceRole.OWNER.value
    )
    db.add(member)
    record_audit_event(
        db,
        "workspace.created",
        actor_user_id=current_user.id,
        workspace_id=ws.id,
        resource_type="workspace",
        resource_id=str(ws.id),
        correlation_id=_corr(request),
    )
    db.commit()
    db.refresh(ws)
    return WorkspaceResponse(
        id=ws.id,
        name=ws.name,
        slug=ws.slug,
        owner_id=ws.owner_id,
        role=WorkspaceRole.OWNER.value,
        created_at=ws.created_at,
    )


@router.delete("/{workspace_id}", response_model=MessageResponse)
def delete_workspace(
    workspace_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MessageResponse:
    require_workspace_permission(
        db,
        workspace_id,
        current_user.id,
        Permission.WORKSPACE_DELETE,
        correlation_id=_corr(request),
    )
    ws = db.execute(select(Workspace).where(Workspace.id == workspace_id)).scalar_one_or_none()
    if ws is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")
    record_audit_event(
        db,
        "workspace.deleted",
        actor_user_id=current_user.id,
        workspace_id=workspace_id,
        resource_type="workspace",
        resource_id=str(workspace_id),
        correlation_id=_corr(request),
    )
    db.delete(ws)
    db.commit()
    return MessageResponse(message="Workspace deleted.")


@router.post(
    "/{workspace_id}/members",
    response_model=WorkspaceMemberResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_workspace_member(
    workspace_id: uuid.UUID,
    payload: WorkspaceMemberAddRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WorkspaceMemberResponse:
    actor_membership = require_workspace_permission(
        db,
        workspace_id,
        current_user.id,
        Permission.MEMBERS_MANAGE,
        correlation_id=_corr(request),
    )
    # Prevent privilege escalation: only Owners can assign the Owner role.
    if (
        payload.role == WorkspaceRole.OWNER
        and actor_membership.role != WorkspaceRole.OWNER.value
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a workspace Owner can assign the Owner role.",
        )

    target_user = db.execute(
        select(User).where(User.email == payload.email.strip().lower())
    ).scalar_one_or_none()
    if target_user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    existing = db.execute(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == target_user.id,
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="User is already a workspace member."
        )

    member = WorkspaceMember(
        workspace_id=workspace_id,
        user_id=target_user.id,
        role=payload.role.value,
    )
    db.add(member)
    record_audit_event(
        db,
        "workspace.member_added",
        actor_user_id=current_user.id,
        workspace_id=workspace_id,
        resource_type="workspace_member",
        resource_id=str(target_user.id),
        correlation_id=_corr(request),
        metadata={"assigned_role": payload.role.value},
    )
    db.commit()
    db.refresh(member)
    return WorkspaceMemberResponse(
        id=member.id,
        workspace_id=member.workspace_id,
        user_id=member.user_id,
        role=member.role,
        created_at=member.created_at,
    )
