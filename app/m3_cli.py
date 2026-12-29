"""Small local operator CLI for tenant creation and PDF ingestion."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from uuid import UUID

from app.config import Settings
from app.db.session import create_session_factory
from app.repositories.tenants import create_tenant, get_tenant
from app.services.document_service import DocumentService, DocumentServiceError
from app.storage.local import LocalDocumentStorage


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Local M3 tenant and invoice ingestion tools")
    commands = parser.add_subparsers(dest="command", required=True)
    tenant = commands.add_parser("tenant-create", help="Create one tenant")
    tenant.add_argument("name")
    tenant.add_argument("--slug")
    upload = commands.add_parser("upload", help="Store and process one PDF for a tenant")
    upload.add_argument("tenant_id")
    upload.add_argument("pdf")
    upload.add_argument("--allow-duplicate", action="store_true")
    retry = commands.add_parser("retry", help="Reprocess a stored tenant document")
    retry.add_argument("tenant_id")
    retry.add_argument("document_id")
    retry.add_argument(
        "--recover-interrupted",
        action="store_true",
        help="Recover a document left processing after confirming its prior process stopped",
    )
    audit = commands.add_parser("audit-storage", help="Report missing and orphan PDF objects for one tenant")
    audit.add_argument("tenant_id")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings()
    engine, sessions = create_session_factory(settings)
    try:
        if args.command == "tenant-create":
            with sessions.begin() as session:
                tenant = create_tenant(session, args.name, args.slug)
                result = {"tenant_id": str(tenant.id), "name": tenant.name, "slug": tenant.slug}
        else:
            try:
                tenant_id = UUID(args.tenant_id)
                document_id = UUID(args.document_id) if args.command == "retry" else None
            except ValueError as exc:
                raise DocumentServiceError("Tenant or document ID is not a valid UUID") from exc
            if args.command == "upload":
                path = Path(args.pdf)
                if not path.is_file():
                    raise DocumentServiceError("PDF path does not identify a file")
                with path.open("rb") as handle:
                    content = handle.read(settings.max_upload_bytes + 1)
                if len(content) > settings.max_upload_bytes:
                    raise DocumentServiceError("PDF exceeds the configured upload size limit")
            with sessions() as session:
                if get_tenant(session, tenant_id) is None:
                    raise DocumentServiceError("Tenant was not found")
            service = DocumentService(sessions, LocalDocumentStorage(settings.storage_root, settings.max_upload_bytes), settings)
            if args.command == "upload":
                result = service.upload_and_process(tenant_id, path.name, content, allow_duplicate=args.allow_duplicate)
            elif args.command == "retry":
                result = service.retry(tenant_id, document_id, recover_interrupted=args.recover_interrupted)
            else:
                result = service.audit_storage(tenant_id)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (DocumentServiceError, OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
