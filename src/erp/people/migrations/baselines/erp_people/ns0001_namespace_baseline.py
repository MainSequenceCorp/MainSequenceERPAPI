"""Initialize people in its MetaTables namespace."""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "ns0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""

    op.create_table(
        "audit_event",
        sa.Column("context", sa.JSON(), nullable=False),
        sa.Column("resource", sa.String(length=24), nullable=False),
        sa.Column("record_uid", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_people",
    )
    with op.batch_alter_table("audit_event", schema="erp_people") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_people_audit_event_record_uid"), ["record_uid"], unique=False
        )

    op.create_table(
        "department",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.String(length=2000), nullable=False),
        sa.Column("operating_company_uid", sa.Uuid(), nullable=False),
        sa.Column("company_name", sa.String(length=200), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint("state IN ('active','archived')", name="ck_people_department_state"),
        sa.CheckConstraint("version >= 1", name="ck_people_department_version"),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint("operating_company_uid", "name", name="uq_people_department_name"),
        schema="erp_people",
    )
    with op.batch_alter_table("department", schema="erp_people") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_people_department_operating_company_uid"),
            ["operating_company_uid"],
            unique=False,
        )

    op.create_table(
        "employee",
        sa.Column("name", sa.String(length=511), nullable=False),
        sa.Column("person_uid", sa.Uuid(), nullable=False),
        sa.Column("operating_company_uid", sa.Uuid(), nullable=False),
        sa.Column("company_name", sa.String(length=200), nullable=False),
        sa.Column("department_uid", sa.Uuid(), nullable=True),
        sa.Column("department_name", sa.String(length=200), nullable=False),
        sa.Column("job_title", sa.String(length=200), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint("state IN ('active','archived')", name="ck_people_employee_state"),
        sa.CheckConstraint(
            "end_date IS NULL OR (start_date IS NOT NULL AND end_date >= start_date)",
            name="ck_people_employee_dates",
        ),
        sa.CheckConstraint("version >= 1", name="ck_people_employee_version"),
        sa.ForeignKeyConstraint(
            ["department_uid"], ["erp_people.department.uid"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "person_uid", "operating_company_uid", name="uq_people_employee_person_company"
        ),
        schema="erp_people",
    )
    with op.batch_alter_table("employee", schema="erp_people") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_people_employee_department_uid"), ["department_uid"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_people_employee_operating_company_uid"),
            ["operating_company_uid"],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f("ix_erp_people_employee_person_uid"), ["person_uid"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_erp_people_employee_state"), ["state"], unique=False)

    op.create_table(
        "absence_request",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("employee_uid", sa.Uuid(), nullable=False),
        sa.Column("employee_name", sa.String(length=511), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("decision_by_uid", sa.Uuid(), nullable=True),
        sa.Column("decision_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancellation_reason", sa.String(length=1000), nullable=False),
        sa.Column("decision_note", sa.String(length=1000), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_uid", sa.Uuid(), nullable=False),
        sa.Column("updated_by_uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "state IN ('draft','submitted','approved','rejected','cancelled')",
            name="ck_people_absence_state",
        ),
        sa.CheckConstraint("end_date >= start_date", name="ck_people_absence_dates"),
        sa.CheckConstraint("version >= 1", name="ck_people_absence_version"),
        sa.ForeignKeyConstraint(["employee_uid"], ["erp_people.employee.uid"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("uid"),
        schema="erp_people",
    )
    with op.batch_alter_table("absence_request", schema="erp_people") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_people_absence_request_employee_uid"), ["employee_uid"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_erp_people_absence_request_state"), ["state"], unique=False
        )

    op.create_table(
        "private_revision",
        sa.Column("environment_uid", sa.Uuid(), nullable=False),
        sa.Column("company_uid", sa.Uuid(), nullable=False),
        sa.Column("employee_uid", sa.Uuid(), nullable=False),
        sa.Column("subject_uid", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("actor_uid", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("request_digest", sa.String(length=64), nullable=False),
        sa.Column("decision", sa.JSON(), nullable=False),
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.CheckConstraint("version > 0", name="ck_people_private_version"),
        sa.ForeignKeyConstraint(
            ["employee_uid"],
            ["erp_people.employee.uid"],
        ),
        sa.PrimaryKeyConstraint("uid"),
        sa.UniqueConstraint(
            "environment_uid", "kind", "subject_uid", "version", name="uq_people_private_version"
        ),
        schema="erp_people",
    )
    with op.batch_alter_table("private_revision", schema="erp_people") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_erp_people_private_revision_employee_uid"),
            ["employee_uid"],
            unique=False,
        )


def downgrade() -> None:
    """Downgrade schema."""

    with op.batch_alter_table("private_revision", schema="erp_people") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_people_private_revision_employee_uid"))

    op.drop_table("private_revision", schema="erp_people")
    with op.batch_alter_table("absence_request", schema="erp_people") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_people_absence_request_state"))
        batch_op.drop_index(batch_op.f("ix_erp_people_absence_request_employee_uid"))

    op.drop_table("absence_request", schema="erp_people")
    with op.batch_alter_table("employee", schema="erp_people") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_people_employee_state"))
        batch_op.drop_index(batch_op.f("ix_erp_people_employee_person_uid"))
        batch_op.drop_index(batch_op.f("ix_erp_people_employee_operating_company_uid"))
        batch_op.drop_index(batch_op.f("ix_erp_people_employee_department_uid"))

    op.drop_table("employee", schema="erp_people")
    with op.batch_alter_table("department", schema="erp_people") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_people_department_operating_company_uid"))

    op.drop_table("department", schema="erp_people")
    with op.batch_alter_table("audit_event", schema="erp_people") as batch_op:
        batch_op.drop_index(batch_op.f("ix_erp_people_audit_event_record_uid"))

    op.drop_table("audit_event", schema="erp_people")
