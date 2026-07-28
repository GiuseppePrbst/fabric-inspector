"""Transport-neutral structured response and safe error conversion."""

from typing import Any
from uuid import uuid4

from fabric_inspector.errors import FabricInspectorError
from fabric_inspector.logging import get_logger
from fabric_inspector.models import ErrorPayload, ToolResponse
from fabric_inspector.security.redaction import redact


def success(data: Any) -> ToolResponse[Any]:
    """Wrap successful structured data."""
    return ToolResponse(status="ok", data=data)


def failure(error: Exception, *, event: str = "operation_error") -> ToolResponse[Any]:
    """Convert an exception into a safe structured response."""
    correlation_id = str(uuid4())
    logger = get_logger()
    if isinstance(error, FabricInspectorError):
        safe_details = redact(error.details)
        details = safe_details if isinstance(safe_details, dict) else {}
        logger.warning(
            event,
            error_code=error.code,
            correlation_id=correlation_id,
            details=details,
        )
        return ToolResponse(
            status="unavailable" if error.code == "capability_unavailable" else "error",
            error=ErrorPayload(
                code=error.code,
                message=error.safe_message,
                correlation_id=correlation_id,
                details=details,
            ),
        )
    logger.exception(
        event,
        error_type=type(error).__name__,
        correlation_id=correlation_id,
    )
    return ToolResponse(
        status="error",
        error=ErrorPayload(
            code="internal_error",
            message="An unexpected internal error occurred",
            correlation_id=correlation_id,
        ),
    )
