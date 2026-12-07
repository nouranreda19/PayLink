from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID


@dataclass(frozen=True, slots=True)
class BillerServiceInfo:
    biller_id: UUID
    biller_code: str
    service_id: UUID
    service_code: str
    is_active: bool


class CatalogValidationError(Exception):
    """Raised when biller is disabled or required input fields are missing/invalid."""


class CatalogPort(Protocol):
    def validate_and_get_service(
        self,
        biller_id: UUID,
        service_id: UUID,
        input_fields: dict[str, Any],
    ) -> BillerServiceInfo:
        """Ensure biller/service are active and validate required input_fields."""
        ...