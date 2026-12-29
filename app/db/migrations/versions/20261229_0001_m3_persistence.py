"""Create tenant-scoped invoice persistence tables."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261229_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tenants",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("slug", sa.String(100), nullable=True),
        sa.Column("status", sa.String(20), server_default="active", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_tenants"),
        sa.UniqueConstraint("slug", name="uq_tenants_slug"),
    )
    op.create_table(
        "documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("original_filename", sa.String(255), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.CHAR(64), nullable=False),
        sa.Column("document_type", sa.String(40), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("pages_with_text", sa.Integer(), nullable=True),
        sa.Column("last_error_code", sa.String(100), nullable=True),
        sa.Column("last_error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE", name="fk_documents_tenant_id_tenants"),
        sa.PrimaryKeyConstraint("id", name="pk_documents"),
        sa.UniqueConstraint("storage_key", name="uq_documents_storage_key"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_documents_tenant_id_id"),
    )
    op.create_index("ix_documents_tenant_created", "documents", ["tenant_id", "created_at"])
    op.create_index("ix_documents_tenant_sha256", "documents", ["tenant_id", "sha256"])
    op.create_table(
        "invoices",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_type", sa.String(40), nullable=False),
        sa.Column("invoice_number", sa.String(150), nullable=True),
        sa.Column("invoice_date", sa.Date(), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("currency", sa.CHAR(3), nullable=True),
        sa.Column("supplier_name", sa.String(255), nullable=True),
        sa.Column("buyer_name", sa.String(255), nullable=True),
        sa.Column("supplier_tax_id", sa.String(100), nullable=True),
        sa.Column("buyer_tax_id", sa.String(100), nullable=True),
        sa.Column("supplier_email", sa.String(255), nullable=True),
        sa.Column("buyer_email", sa.String(255), nullable=True),
        sa.Column("supplier_address", sa.Text(), nullable=True),
        sa.Column("buyer_address", sa.Text(), nullable=True),
        sa.Column("subtotal", sa.Numeric(18, 4), nullable=True),
        sa.Column("tax_total", sa.Numeric(18, 4), nullable=True),
        sa.Column("discount_total", sa.Numeric(18, 4), nullable=True),
        sa.Column("shipping_total", sa.Numeric(18, 4), nullable=True),
        sa.Column("total_amount", sa.Numeric(18, 4), nullable=True),
        sa.Column("payment_status", sa.String(30), nullable=False),
        sa.Column("extraction_snapshot", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE", name="fk_invoices_tenant_id_tenants"),
        sa.ForeignKeyConstraint(["tenant_id", "document_id"], ["documents.tenant_id", "documents.id"], ondelete="CASCADE", name="fk_invoices_tenant_document"),
        sa.PrimaryKeyConstraint("id", name="pk_invoices"),
        sa.UniqueConstraint("tenant_id", "document_id", name="uq_invoices_tenant_document"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_invoices_tenant_id_id"),
    )
    op.create_index("ix_invoices_tenant_date", "invoices", ["tenant_id", "invoice_date"])
    op.create_index("ix_invoices_tenant_number", "invoices", ["tenant_id", "invoice_number"])
    op.create_index("ix_invoices_tenant_supplier", "invoices", ["tenant_id", "supplier_name"])
    op.create_table(
        "processing_attempts",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("provider", sa.String(40), nullable=False),
        sa.Column("model_name", sa.String(100), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.BigInteger(), nullable=True),
        sa.Column("pages_sent", postgresql.JSONB(), nullable=True),
        sa.Column("error_code", sa.String(100), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE", name="fk_processing_attempts_tenant_id_tenants"),
        sa.ForeignKeyConstraint(["tenant_id", "document_id"], ["documents.tenant_id", "documents.id"], ondelete="CASCADE", name="fk_attempt_tenant_document"),
        sa.PrimaryKeyConstraint("id", name="pk_processing_attempts"),
        sa.UniqueConstraint("tenant_id", "document_id", "attempt_number", name="uq_attempt_tenant_document_number"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_attempt_tenant_id_id"),
    )
    op.create_table(
        "invoice_line_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("invoice_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("quantity", sa.Numeric(18, 6), nullable=True),
        sa.Column("unit_price", sa.Numeric(18, 4), nullable=True),
        sa.Column("line_total", sa.Numeric(18, 4), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE", name="fk_invoice_line_items_tenant_id_tenants"),
        sa.ForeignKeyConstraint(["tenant_id", "invoice_id"], ["invoices.tenant_id", "invoices.id"], ondelete="CASCADE", name="fk_invoice_items_tenant_invoice"),
        sa.PrimaryKeyConstraint("id", name="pk_invoice_line_items"),
        sa.UniqueConstraint("tenant_id", "invoice_id", "line_number", name="uq_invoice_items_tenant_invoice_line"),
    )
    op.create_table(
        "invoice_tax_details",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("invoice_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("tax_type", sa.String(100), nullable=False),
        sa.Column("rate", sa.Numeric(12, 6), nullable=True),
        sa.Column("amount", sa.Numeric(18, 4), nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE", name="fk_invoice_tax_details_tenant_id_tenants"),
        sa.ForeignKeyConstraint(["tenant_id", "invoice_id"], ["invoices.tenant_id", "invoices.id"], ondelete="CASCADE", name="fk_invoice_taxes_tenant_invoice"),
        sa.PrimaryKeyConstraint("id", name="pk_invoice_tax_details"),
        sa.UniqueConstraint("tenant_id", "invoice_id", "line_number", name="uq_invoice_taxes_tenant_invoice_line"),
    )
    op.create_table(
        "validation_findings",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("processing_attempt_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("code", sa.String(100), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("field_path", sa.String(200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE", name="fk_validation_findings_tenant_id_tenants"),
        sa.ForeignKeyConstraint(["tenant_id", "processing_attempt_id"], ["processing_attempts.tenant_id", "processing_attempts.id"], ondelete="CASCADE", name="fk_findings_tenant_attempt"),
        sa.PrimaryKeyConstraint("id", name="pk_validation_findings"),
    )


def downgrade() -> None:
    op.drop_table("validation_findings")
    op.drop_table("invoice_tax_details")
    op.drop_table("invoice_line_items")
    op.drop_table("processing_attempts")
    op.drop_index("ix_invoices_tenant_supplier", table_name="invoices")
    op.drop_index("ix_invoices_tenant_number", table_name="invoices")
    op.drop_index("ix_invoices_tenant_date", table_name="invoices")
    op.drop_table("invoices")
    op.drop_index("ix_documents_tenant_sha256", table_name="documents")
    op.drop_index("ix_documents_tenant_created", table_name="documents")
    op.drop_table("documents")
    op.drop_table("tenants")
