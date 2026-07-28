"""Safe, bounded access to the locally synchronized OneLake folder."""

import json
import os
import stat
import subprocess
import sys
from collections import deque
from datetime import UTC, datetime
from importlib.util import find_spec
from pathlib import Path, PureWindowsPath
from typing import Literal, TypedDict, cast

from fabric_inspector.errors import (
    CapabilityUnavailableError,
    LimitExceededError,
    PathSecurityError,
    ResourceNotFoundError,
    UnsupportedFileError,
)
from fabric_inspector.models import (
    OneLakeDeltaInspectionData,
    OneLakeEntry,
    OneLakeFileInfoData,
    OneLakeListData,
    OneLakeParquetInspectionData,
    OneLakeSchemaField,
    OneLakeStatusData,
    OneLakeTextData,
)
from fabric_inspector.settings import Settings

ALLOWED_EXTENSIONS = frozenset(
    {".json", ".csv", ".parquet", ".sql", ".py", ".ipynb", ".txt", ".yaml", ".yml"}
)
TEXT_EXTENSIONS = frozenset({".json", ".csv", ".sql", ".py", ".ipynb", ".txt", ".yaml", ".yml"})

_FILE_ATTRIBUTE_OFFLINE = getattr(stat, "FILE_ATTRIBUTE_OFFLINE", 0x00001000)
_FILE_ATTRIBUTE_RECALL_ON_OPEN = getattr(
    stat,
    "FILE_ATTRIBUTE_RECALL_ON_OPEN",
    0x00040000,
)
_FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = getattr(
    stat,
    "FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS",
    0x00400000,
)
_PLACEHOLDER_ATTRIBUTES = (
    _FILE_ATTRIBUTE_OFFLINE | _FILE_ATTRIBUTE_RECALL_ON_OPEN | _FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS
)


class _DeltaWorkerData(TypedDict):
    version: int
    name: str | None
    description: str | None
    created_time: int | None
    partition_columns: list[str]
    active_file_count: int
    min_reader_version: int
    min_writer_version: int
    reader_features: list[str]
    writer_features: list[str]
    configuration_keys: list[str]
    schema: list[dict[str, object]]


class LocalOneLakeAdapter:
    """Inspect a local OneLake sync root without writing or implicit bulk reads."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def detect_root(self) -> tuple[Path, Literal["windows", "wsl", "other"], bool]:
        """Select the configured or conventional OneLake root for this platform."""
        if os.name == "nt":
            configured = self._settings.onelake_local_path_windows
            return (
                configured or Path.home() / "OneLake - Microsoft",
                "windows",
                configured is not None,
            )
        if self._is_wsl():
            configured = self._settings.onelake_local_path_wsl
            default = Path("/mnt/c/Users") / Path.home().name / "OneLake - Microsoft"
            return configured or default, "wsl", configured is not None
        configured = self._settings.onelake_local_path_wsl
        return configured or Path.home() / "OneLake - Microsoft", "other", configured is not None

    def status(self) -> OneLakeStatusData:
        """Return availability without reading file content."""
        root, platform, configured = self.detect_root()
        try:
            exists = root.exists()
            accessible = exists and root.is_dir() and os.access(root, os.R_OK)
        except OSError as exc:
            return OneLakeStatusData(
                status="unavailable",
                platform=platform,
                path_configured=configured,
                path_exists=False,
                path_accessible=False,
                root_path=str(root),
                reason=f"OneLake path check failed: {type(exc).__name__}",
            )
        if not exists:
            return OneLakeStatusData(
                status="unavailable",
                platform=platform,
                path_configured=configured,
                path_exists=False,
                path_accessible=False,
                root_path=str(root),
                reason="Local OneLake path does not exist",
            )
        if not root.is_dir():
            return OneLakeStatusData(
                status="unavailable",
                platform=platform,
                path_configured=configured,
                path_exists=True,
                path_accessible=False,
                root_path=str(root),
                reason="Configured OneLake path is not a directory",
            )
        if not accessible:
            return OneLakeStatusData(
                status="unavailable",
                platform=platform,
                path_configured=configured,
                path_exists=True,
                path_accessible=False,
                root_path=str(root),
                reason="Local OneLake path is not readable",
            )
        return OneLakeStatusData(
            status="available",
            platform=platform,
            path_configured=configured,
            path_exists=True,
            path_accessible=True,
            root_path=str(root),
        )

    def list_entries(
        self,
        *,
        relative_path: str,
        recursive: bool,
        max_depth: int,
        max_results: int,
        extensions: list[str] | None,
        availability: Literal["local", "placeholder", "unknown"] | None = None,
    ) -> OneLakeListData:
        """List bounded metadata below the configured root."""
        root = self._available_root()
        target = self._safe_path(root, relative_path, allow_root=True)
        if not target.exists():
            raise ResourceNotFoundError("OneLake directory does not exist")
        if not target.is_dir():
            raise UnsupportedFileError("OneLake list path must be a directory")
        if self._availability(target) == "placeholder":
            raise CapabilityUnavailableError("OneLake directory is not available locally")

        limit = min(max_results, self._settings.onelake_max_results)
        depth_limit = min(max_depth, self._settings.onelake_max_depth) if recursive else 0
        extension_filter = self._normalize_extensions(extensions)
        entries: list[OneLakeEntry] = []
        queue: deque[tuple[Path, int]] = deque([(target, 0)])
        truncated = False

        while queue:
            directory, depth = queue.popleft()
            try:
                children = sorted(directory.iterdir(), key=lambda item: item.name.casefold())
            except PermissionError as exc:
                raise CapabilityUnavailableError("OneLake directory is not readable") from exc
            except OSError as exc:
                raise CapabilityUnavailableError(
                    f"OneLake directory listing failed: {type(exc).__name__}"
                ) from exc

            for child in children:
                if self._is_link_or_junction(child):
                    continue
                entry = self._entry(root, child)
                include = (availability is None or entry.availability == availability) and (
                    entry.kind == "directory"
                    or (
                        entry.extension is not None
                        and (extension_filter is None or entry.extension in extension_filter)
                        and entry.extension in ALLOWED_EXTENSIONS
                    )
                )
                if include:
                    if len(entries) >= limit:
                        truncated = True
                        queue.clear()
                        break
                    entries.append(entry)
                if (
                    recursive
                    and depth < depth_limit
                    and entry.kind == "directory"
                    and entry.availability == "local"
                ):
                    queue.append((child, depth + 1))

        return OneLakeListData(
            root=str(root),
            path=self._relative(root, target),
            entries=entries,
            truncated=truncated,
        )

    def file_info(self, relative_path: str) -> OneLakeFileInfoData:
        """Return metadata for one safe relative path."""
        root = self._available_root()
        target = self._safe_path(root, relative_path, allow_root=False)
        if not target.exists():
            raise ResourceNotFoundError("OneLake path does not exist")
        return OneLakeFileInfoData(root=str(root), entry=self._entry(root, target))

    def read_text(self, relative_path: str, max_bytes: int | None) -> OneLakeTextData:
        """Read a small local UTF-8 text file under explicit limits."""
        root = self._available_root()
        target = self._safe_path(root, relative_path, allow_root=False)
        if not target.exists():
            raise ResourceNotFoundError("OneLake file does not exist")
        if not target.is_file():
            raise UnsupportedFileError("OneLake text path must be a file")

        extension = target.suffix.casefold()
        if extension not in TEXT_EXTENSIONS:
            raise UnsupportedFileError(f"Text reading is not allowed for extension '{extension}'")
        if self._availability(target) == "placeholder":
            raise CapabilityUnavailableError("OneLake file is a placeholder and is not local")

        configured_limit = self._settings.onelake_text_max_bytes
        if max_bytes is not None and max_bytes > configured_limit:
            raise LimitExceededError(
                f"Requested byte limit exceeds configured maximum of {configured_limit}"
            )
        limit = max_bytes or configured_limit
        try:
            size = target.stat().st_size
            if size > limit:
                raise LimitExceededError(f"File exceeds the {limit}-byte read limit")
            with target.open("rb") as handle:
                content_bytes = handle.read(limit + 1)
        except PermissionError as exc:
            raise CapabilityUnavailableError("OneLake file is not readable") from exc
        except OSError as exc:
            raise CapabilityUnavailableError(
                f"OneLake file read failed: {type(exc).__name__}"
            ) from exc
        if len(content_bytes) > limit:
            raise LimitExceededError(f"File exceeds the {limit}-byte read limit")
        try:
            content = content_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise UnsupportedFileError("OneLake text file is not valid UTF-8") from exc
        encoding: Literal["utf-8", "utf-8-sig"] = (
            "utf-8-sig" if content_bytes.startswith(b"\xef\xbb\xbf") else "utf-8"
        )
        return OneLakeTextData(
            root=str(root),
            path=self._relative(root, target),
            content=content,
            bytes_read=len(content_bytes),
            encoding=encoding,
        )

    @staticmethod
    def format_inspection_status() -> tuple[bool, str | None]:
        """Return whether both metadata-only columnar readers are installed."""
        missing = [
            name
            for name, module in (("Parquet", "pyarrow"), ("Delta", "deltalake"))
            if find_spec(module) is None
        ]
        if missing:
            return False, f"{' and '.join(missing)} inspection dependencies are unavailable"
        return True, None

    def inspect_parquet(self, relative_path: str) -> OneLakeParquetInspectionData:
        """Read bounded Parquet footer metadata without loading row data."""
        from pyarrow import ArrowException  # type: ignore[import-untyped]
        from pyarrow.parquet import ParquetFile  # type: ignore[import-untyped]

        root = self._available_root()
        target = self._safe_path(root, relative_path, allow_root=False)
        if not target.exists():
            raise ResourceNotFoundError("OneLake Parquet file does not exist")
        if not target.is_file() or target.suffix.casefold() != ".parquet":
            raise UnsupportedFileError("Parquet inspection requires a .parquet file")
        if self._availability(target) != "local":
            raise CapabilityUnavailableError("OneLake Parquet file is not available locally")

        try:
            size = target.stat().st_size
            footer_size = self._parquet_footer_size(target, size)
            parquet = ParquetFile(
                target,
                thrift_string_size_limit=self._settings.onelake_parquet_max_footer_bytes,
                thrift_container_size_limit=self._settings.onelake_parquet_max_footer_bytes,
            )
            metadata = parquet.metadata
            schema = [
                OneLakeSchemaField(
                    name=field.name,
                    data_type=str(field.type),
                    nullable=field.nullable,
                )
                for field in parquet.schema_arrow
            ]
        except PermissionError as exc:
            raise CapabilityUnavailableError("OneLake Parquet file is not readable") from exc
        except (ArrowException, OSError, ValueError) as exc:
            raise UnsupportedFileError("OneLake Parquet metadata is invalid") from exc

        return OneLakeParquetInspectionData(
            path=self._relative(root, target),
            size_bytes=size,
            row_count=metadata.num_rows,
            row_group_count=metadata.num_row_groups,
            column_count=metadata.num_columns,
            metadata_bytes=footer_size,
            format_version=metadata.format_version,
            created_by=metadata.created_by,
            schema=schema,
            inspected_at=datetime.now(tz=UTC),
        )

    def inspect_delta(self, relative_path: str) -> OneLakeDeltaInspectionData:
        """Read bounded Delta log metadata without opening table data files."""
        root = self._available_root()
        target = self._safe_path(root, relative_path, allow_root=False)
        if not target.exists():
            raise ResourceNotFoundError("OneLake Delta directory does not exist")
        if not target.is_dir():
            raise UnsupportedFileError("Delta inspection requires a table directory")
        if self._availability(target) != "local":
            raise CapabilityUnavailableError("OneLake Delta directory is not available locally")

        log_directory = target / "_delta_log"
        if not log_directory.exists() or not log_directory.is_dir():
            raise UnsupportedFileError("OneLake directory is not a Delta table")
        self._assert_local_delta_log(log_directory)

        metadata = self._run_delta_worker(target)
        created_time = metadata.get("created_time")
        created_at = (
            datetime.fromtimestamp(int(created_time) / 1000, tz=UTC)
            if created_time is not None
            else None
        )
        return OneLakeDeltaInspectionData(
            path=self._relative(root, target),
            version=metadata["version"],
            name=metadata["name"],
            description=metadata["description"],
            created_at=created_at,
            partition_columns=metadata["partition_columns"],
            active_file_count=metadata["active_file_count"],
            min_reader_version=metadata["min_reader_version"],
            min_writer_version=metadata["min_writer_version"],
            reader_features=metadata["reader_features"],
            writer_features=metadata["writer_features"],
            configuration_keys=metadata["configuration_keys"],
            schema=[OneLakeSchemaField.model_validate(item) for item in metadata["schema"]],
            inspected_at=datetime.now(tz=UTC),
        )

    @staticmethod
    def _run_delta_worker(target: Path) -> _DeltaWorkerData:
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            completed = subprocess.run(
                [sys.executable, "-m", "fabric_inspector.delta_worker"],
                input=json.dumps({"path": str(target)}),
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
                creationflags=creation_flags,
            )
        except subprocess.TimeoutExpired as exc:
            raise CapabilityUnavailableError(
                "Delta metadata inspection exceeded the 30-second limit"
            ) from exc
        except OSError as exc:
            raise CapabilityUnavailableError("Delta metadata reader could not start") from exc
        try:
            payload = json.loads(completed.stdout)
        except (json.JSONDecodeError, TypeError) as exc:
            raise UnsupportedFileError("OneLake Delta metadata is invalid") from exc
        if completed.returncode != 0 or payload.get("status") != "ok":
            raise UnsupportedFileError("OneLake Delta metadata is invalid")
        data = payload.get("data")
        if not isinstance(data, dict):
            raise UnsupportedFileError("OneLake Delta metadata is invalid")
        return cast(_DeltaWorkerData, data)

    def _parquet_footer_size(self, target: Path, size: int) -> int:
        if size < 12:
            raise UnsupportedFileError("OneLake Parquet file is too small")
        try:
            with target.open("rb") as handle:
                handle.seek(-8, os.SEEK_END)
                trailer = handle.read(8)
        except PermissionError as exc:
            raise CapabilityUnavailableError("OneLake Parquet file is not readable") from exc
        if len(trailer) != 8 or trailer[4:] != b"PAR1":
            raise UnsupportedFileError("OneLake Parquet footer is invalid")
        footer_size = int.from_bytes(trailer[:4], byteorder="little", signed=False)
        if footer_size > self._settings.onelake_parquet_max_footer_bytes:
            raise LimitExceededError("Parquet footer exceeds the configured metadata limit")
        if footer_size + 8 > size:
            raise UnsupportedFileError("OneLake Parquet footer length is invalid")
        return footer_size

    def _assert_local_delta_log(self, log_directory: Path) -> None:
        if self._is_link_or_junction(log_directory):
            raise PathSecurityError("Symbolic links and junctions are not allowed")
        if self._availability(log_directory) != "local":
            raise CapabilityUnavailableError("Delta log metadata is not available locally")
        queue: deque[tuple[Path, int]] = deque([(log_directory, 0)])
        entries_seen = 0
        while queue:
            directory, depth = queue.popleft()
            try:
                children = directory.iterdir()
                for child in children:
                    entries_seen += 1
                    if entries_seen > self._settings.onelake_delta_max_log_entries:
                        raise LimitExceededError("Delta log exceeds the configured entry limit")
                    if self._is_link_or_junction(child):
                        raise PathSecurityError("Symbolic links and junctions are not allowed")
                    if self._availability(child) != "local":
                        raise CapabilityUnavailableError(
                            "Delta log metadata is not fully available locally"
                        )
                    if child.is_dir():
                        if depth >= 3:
                            raise LimitExceededError("Delta log directory depth exceeds safe limit")
                        queue.append((child, depth + 1))
            except PermissionError as exc:
                raise CapabilityUnavailableError("OneLake Delta log is not readable") from exc
            except OSError as exc:
                raise CapabilityUnavailableError(
                    f"OneLake Delta log inspection failed: {type(exc).__name__}"
                ) from exc

    def _available_root(self) -> Path:
        status = self.status()
        if status.status != "available" or status.root_path is None:
            raise CapabilityUnavailableError(status.reason or "Local OneLake is unavailable")
        return Path(status.root_path).resolve(strict=True)

    def _safe_path(self, root: Path, relative_path: str, *, allow_root: bool) -> Path:
        value = relative_path.strip()
        if not value:
            if allow_root:
                return root
            raise PathSecurityError("A relative OneLake path is required")
        windows_path = PureWindowsPath(value)
        candidate_path = Path(value)
        if candidate_path.is_absolute() or windows_path.is_absolute() or windows_path.drive:
            raise PathSecurityError("Absolute OneLake paths are not allowed")
        if ".." in candidate_path.parts or ".." in windows_path.parts:
            raise PathSecurityError("OneLake path traversal is not allowed")

        raw_target = root / candidate_path
        current = root
        for part in candidate_path.parts:
            current /= part
            if current.exists() and self._is_link_or_junction(current):
                raise PathSecurityError("Symbolic links and junctions are not allowed")

        target = raw_target.resolve(strict=False)
        try:
            if os.path.commonpath((str(root), str(target))) != str(root):
                raise PathSecurityError("OneLake path escapes the configured root")
        except ValueError as exc:
            raise PathSecurityError("OneLake path is on a different filesystem") from exc

        return target

    @staticmethod
    def _is_link_or_junction(path: Path) -> bool:
        is_junction = getattr(os.path, "isjunction", lambda _path: False)
        return path.is_symlink() or bool(is_junction(path))

    @staticmethod
    def _is_wsl() -> bool:
        try:
            return "microsoft" in Path("/proc/version").read_text(encoding="utf-8").casefold()
        except OSError:
            return False

    @staticmethod
    def _availability(
        path: Path,
    ) -> Literal["local", "placeholder", "unknown"]:
        try:
            attributes = getattr(path.stat(follow_symlinks=False), "st_file_attributes", 0)
        except OSError:
            return "unknown"
        return "placeholder" if attributes & _PLACEHOLDER_ATTRIBUTES else "local"

    def _entry(self, root: Path, path: Path) -> OneLakeEntry:
        try:
            result = path.stat(follow_symlinks=False)
        except OSError:
            return OneLakeEntry(
                path=self._relative(root, path),
                kind="other",
                size_bytes=None,
                modified_at=None,
                extension=path.suffix.casefold() or None,
                availability="unknown",
            )
        if stat.S_ISREG(result.st_mode):
            kind: Literal["file", "directory", "other"] = "file"
            size = result.st_size
        elif stat.S_ISDIR(result.st_mode):
            kind = "directory"
            size = None
        else:
            kind = "other"
            size = None
        return OneLakeEntry(
            path=self._relative(root, path),
            kind=kind,
            size_bytes=size,
            modified_at=datetime.fromtimestamp(result.st_mtime, tz=UTC),
            extension=path.suffix.casefold() or None if kind == "file" else None,
            availability=self._availability(path),
        )

    @staticmethod
    def _relative(root: Path, path: Path) -> str:
        relative = path.relative_to(root).as_posix()
        return "." if relative == "." else relative

    @staticmethod
    def _normalize_extensions(extensions: list[str] | None) -> frozenset[str] | None:
        if extensions is None:
            return None
        normalized = frozenset(
            item.casefold() if item.startswith(".") else f".{item.casefold()}"
            for item in extensions
        )
        unsupported = normalized - ALLOWED_EXTENSIONS
        if unsupported:
            names = ", ".join(sorted(unsupported))
            raise UnsupportedFileError(f"Unsupported OneLake extensions: {names}")
        return normalized
