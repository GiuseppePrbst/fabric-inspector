"""Safe domain errors exposed by fabric-inspector."""

from typing import Any


class FabricInspectorError(Exception):
    """Base error carrying a stable public code and safe details."""

    code = "fabric_inspector_error"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.safe_message = message
        self.details = details or {}


class ConfigurationError(FabricInspectorError):
    """Configuration is invalid or incomplete."""

    code = "configuration_error"


class CapabilityUnavailableError(FabricInspectorError):
    """Requested capability is unavailable."""

    code = "capability_unavailable"


class PathSecurityError(FabricInspectorError):
    """A path violates the OneLake root boundary."""

    code = "path_security_error"


class ResourceNotFoundError(FabricInspectorError):
    """Requested resource does not exist."""

    code = "resource_not_found"


class LimitExceededError(FabricInspectorError):
    """A configured safety limit was exceeded."""

    code = "limit_exceeded"


class UnsupportedFileError(FabricInspectorError):
    """A file type or state is unsupported."""

    code = "unsupported_file"


class SqlValidationError(FabricInspectorError):
    """A SQL statement violates the read-only policy."""

    code = "sql_validation_error"


class SqlExecutionError(FabricInspectorError):
    """A validated read-only SQL operation failed safely."""

    code = "sql_execution_error"
