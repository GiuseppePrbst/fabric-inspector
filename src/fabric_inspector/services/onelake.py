"""OneLake application service."""

from fabric_inspector.adapters.local_onelake import LocalOneLakeAdapter
from fabric_inspector.models import (
    OneLakeDeltaInspectionData,
    OneLakeFileInfoData,
    OneLakeListData,
    OneLakeListInput,
    OneLakeParquetInspectionData,
    OneLakePathInput,
    OneLakeReadTextInput,
    OneLakeStatusData,
    OneLakeTextData,
)


class OneLakeService:
    """Expose safe local OneLake operations independent of transport."""

    def __init__(self, adapter: LocalOneLakeAdapter) -> None:
        self._adapter = adapter

    def status(self) -> OneLakeStatusData:
        """Return local OneLake availability."""
        return self._adapter.status()

    def list_entries(self, request: OneLakeListInput) -> OneLakeListData:
        """List safe bounded metadata."""
        return self._adapter.list_entries(
            relative_path=request.path,
            recursive=request.recursive,
            max_depth=request.max_depth,
            max_results=request.max_results,
            extensions=request.extensions,
            availability=request.availability,
        )

    def file_info(self, path: str) -> OneLakeFileInfoData:
        """Return safe file metadata."""
        return self._adapter.file_info(path)

    def read_text(self, request: OneLakeReadTextInput) -> OneLakeTextData:
        """Read bounded UTF-8 content."""
        return self._adapter.read_text(request.path, request.max_bytes)

    def inspect_parquet(
        self,
        request: OneLakePathInput,
    ) -> OneLakeParquetInspectionData:
        """Inspect one local Parquet footer without loading rows."""
        return self._adapter.inspect_parquet(request.path)

    def inspect_delta(self, request: OneLakePathInput) -> OneLakeDeltaInspectionData:
        """Inspect one local Delta transaction log without loading rows."""
        return self._adapter.inspect_delta(request.path)
