from app.db.models import Dataset, DatasetVersion, Investigation, User, Workspace, WorkspaceMember
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session


def test_all_core_tables_created_by_migration(migrated_engine) -> None:
    inspector = inspect(migrated_engine)
    tables = set(inspector.get_table_names())
    expected = {
        "users",
        "workspaces",
        "workspace_members",
        "datasets",
        "dataset_versions",
        "investigations",
        "analysis_artifacts",
        "claims",
        "evidence_nodes",
        "evidence_edges",
        "verification_runs",
        "verification_checks",
        "decisions",
        "audit_events",
        "deletion_requests",
    }
    assert expected.issubset(tables)


def test_create_and_retrieve_workspace_owned_record(db_session: Session) -> None:
    user = User(email="analyst@example.com", full_name="Ada Analyst", is_active=True)
    db_session.add(user)
    db_session.flush()

    workspace = Workspace(name="Finance QA", slug="finance-qa", owner_id=user.id)
    db_session.add(workspace)
    db_session.flush()

    member = WorkspaceMember(workspace_id=workspace.id, user_id=user.id, role="Owner")
    dataset = Dataset(
        workspace_id=workspace.id,
        name="Q4 Revenue Ledger",
        description="Quarterly revenue transactions",
        created_by=user.id,
    )
    db_session.add_all([member, dataset])
    db_session.flush()

    version = DatasetVersion(
        workspace_id=workspace.id,
        dataset_id=dataset.id,
        version_number=1,
        status="profiled",
        format="csv",
        object_key=f"workspaces/{workspace.id}/datasets/{dataset.id}/v1.csv",
        content_sha256="a" * 64,
        byte_size=1024,
        row_count=100,
        column_count=5,
        created_by=user.id,
    )
    db_session.add(version)
    db_session.flush()

    investigation = Investigation(
        workspace_id=workspace.id,
        title="Verify Q4 Revenue Report",
        dataset_version_id=version.id,
        status="draft",
        created_by=user.id,
    )
    db_session.add(investigation)
    db_session.commit()

    fetched = db_session.execute(
        select(Investigation).where(
            Investigation.workspace_id == workspace.id,
            Investigation.id == investigation.id,
        )
    ).scalar_one()

    assert fetched.title == "Verify Q4 Revenue Report"
    assert fetched.workspace_id == workspace.id
    assert fetched.dataset_version_id == version.id
    assert fetched.created_at is not None
