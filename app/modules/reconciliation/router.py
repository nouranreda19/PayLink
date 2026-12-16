import logging
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
    status,
)
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.modules.accounts_wallet.models import User
from app.modules.biller_catalog.models import Biller
from app.modules.reconciliation.events import SettlementFileReceived
from app.modules.reconciliation.locking import SettlementLockError, settlement_file_lock
from app.modules.reconciliation.models import SettlementFile
from app.modules.reconciliation.parser import parse_settlement_csv
from app.modules.reconciliation.publisher import ReconciliationPublisher
from app.modules.reconciliation.report import ReconciliationReportService
from app.modules.reconciliation.repository import ReconciliationRepository
from app.modules.reconciliation.schemas import (
    ReconciliationReportResponse,
    SettlementFileResponse,
)
from app.modules.reconciliation.storage import SettlementStorage
from app.modules.reconciliation.workflow import (
    ReconciliationWorkflow,
    SettlementFileNotFoundError,
)
from app.shared.database import engine, get_db
from app.shared.security.dependencies import require_roles

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/reconciliation",
    tags=["reconciliation"],
)

support_only = require_roles("SUPPORT")

SupportDependency = Annotated[
    User,
    Depends(support_only),
]

DatabaseDependency = Annotated[
    Session,
    Depends(get_db),
]

MAX_FILE_SIZE = 5 * 1024 * 1024


# ==================== Upload Endpoint ====================


@router.post(
    "/upload",
    response_model=SettlementFileResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_settlement_file(
    biller_id: Annotated[UUID, Form()],
    settlement_date: Annotated[date, Form()],
    file: Annotated[UploadFile, File()],
    db: DatabaseDependency,
    support: SupportDependency,
):

    biller = db.get(Biller, str(biller_id))

    if biller is None:
        raise HTTPException(
            status_code=404,
            detail="Biller not found",
        )

    file_name = Path(
        file.filename or ""
    ).name

    if not file_name.lower().endswith(".csv"):
        raise HTTPException(
            status_code=400,
            detail="Only CSV files are allowed",
        )

    if len(file_name) > 255:
        raise HTTPException(
            status_code=400,
            detail="File name is too long",
        )

    raw_content = await file.read(MAX_FILE_SIZE + 1)

    if len(raw_content) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=413,
            detail="Settlement file is too large",
        )

    try:
        content = raw_content.decode("utf-8-sig")
        records = parse_settlement_csv(content)

        references = {
            record.payment_reference
            for record in records
        }

        if len(references) != len(records):
            raise ValueError(
                "Duplicate payment references"
            )

    except ValueError as exc:
        logger.warning(
            "Invalid settlement file: %s",
            file_name,
        )

        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc

    settlement_file = SettlementFile(
        id=str(uuid4()),
        biller_id=str(biller_id),
        settlement_date=settlement_date,
        file_name=file_name,
        uploaded_at=datetime.now(UTC),
    )

    storage = SettlementStorage()
    repository = ReconciliationRepository(db)

    file_id = settlement_file.id

    try:
        storage.save(file_id, content)

        repository.save_report(
            settlement_file,
            [],
        )

    except Exception:
        storage.delete(file_id)
        raise

    event = SettlementFileReceived(
        settlement_file_id=file_id,
    )

    try:
        publisher = ReconciliationPublisher()

        await run_in_threadpool(
            publisher.publish_settlement_received,
            event,
        )

        logger.info(
            "SettlementFileReceived published for file %s",
            file_id,
        )

    except Exception:
        logger.exception(
            "Failed to publish SettlementFileReceived "
            "for file %s. File remains available "
            "for scheduled reconciliation.",
            file_id,
        )

    return settlement_file


# ==================== Run Endpoint ====================


@router.post(
    "/{file_id}/run",
    response_model=ReconciliationReportResponse,
)
def run_reconciliation(
    file_id: UUID,
    db: DatabaseDependency,
    support: SupportDependency,
):

    repository = ReconciliationRepository(db)
    storage = SettlementStorage()

    workflow = ReconciliationWorkflow(
        repository,
        storage,
    )

    try:
        with settlement_file_lock(engine, str(file_id)):
            if storage.is_processed(str(file_id)):
                if repository.get_settlement_file(str(file_id)) is None:
                    raise HTTPException(status_code=404, detail="Settlement file not found")
                return ReconciliationReportService(repository).get_report(str(file_id))
            return workflow.process_existing_file(str(file_id))

    except SettlementLockError as exc:
        raise HTTPException(status_code=503, detail="Settlement lock unavailable") from exc

    except SettlementFileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc

    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail="Settlement CSV file not found",
        ) from exc

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


# ==================== Report Endpoint ====================


@router.get(
    "/{file_id}/report",
    response_model=ReconciliationReportResponse,
)
def get_reconciliation_report(
    file_id: UUID,
    db: DatabaseDependency,
    support: SupportDependency,
):

    repository = ReconciliationRepository(db)
    storage = SettlementStorage()

    settlement_file = repository.get_settlement_file(
        str(file_id)
    )

    if settlement_file is None:
        raise HTTPException(
            status_code=404,
            detail="Settlement file not found",
        )

    if not storage.is_processed(str(file_id)):
        raise HTTPException(
            status_code=409,
            detail="Reconciliation has not been run yet",
        )

    report_service = ReconciliationReportService(
        repository
    )

    return report_service.get_report(str(file_id))