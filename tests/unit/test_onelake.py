"""Safe local OneLake adapter tests using only synthetic temporary data."""

import os
from pathlib import Path
from typing import Any

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]
import pytest

from fabric_inspector.adapters.local_onelake import LocalOneLakeAdapter
from fabric_inspector.errors import (
    CapabilityUnavailableError,
    LimitExceededError,
    PathSecurityError,
    UnsupportedFileError,
)
from fabric_inspector.settings import Settings


def make_adapter(root: Path, **overrides: Any) -> LocalOneLakeAdapter:
    settings = Settings(
        onelake_local_path_windows=root,
        onelake_text_max_bytes=overrides.pop("onelake_text_max_bytes", 256),
        **overrides,
    )
    return LocalOneLakeAdapter(settings)


def make_synthetic_delta(root: Path) -> None:
    log = root / "_delta_log"
    log.mkdir(parents=True)
    log.joinpath("00000000000000000000.json").write_text(
        "\n".join(
            (
                '{"protocol":{"minReaderVersion":1,"minWriterVersion":2}}',
                '{"metaData":{"id":"00000000-0000-0000-0000-000000000001",'
                '"format":{"provider":"parquet","options":{}},'
                '"schemaString":"{\\"type\\":\\"struct\\",\\"fields\\":[{\\"name\\":\\"id\\",'
                '\\"type\\":\\"long\\",\\"nullable\\":true,\\"metadata\\":{}},'
                '{\\"name\\":\\"private_value\\",\\"type\\":\\"string\\",'
                '\\"nullable\\":true,\\"metadata\\":{}}]}",'
                '"partitionColumns":[],"configuration":{},"createdTime":0}}',
                '{"add":{"path":"part-00000.parquet","partitionValues":{},"size":1,'
                '"modificationTime":0,"dataChange":true}}',
            )
        ),
        encoding="utf-8",
    )


def test_status_for_missing_and_valid_roots(tmp_path: Path) -> None:
    missing = make_adapter(tmp_path / "missing").status()
    available = make_adapter(tmp_path).status()

    assert missing.status == "unavailable"
    assert missing.path_exists is False
    assert available.status == "available"


def test_stale_placeholder_metadata_does_not_break_listing(tmp_path: Path) -> None:
    entry = make_adapter(tmp_path)._entry(tmp_path, tmp_path / "stale-placeholder")

    assert entry.kind == "other"
    assert entry.availability == "unknown"
    assert entry.size_bytes is None


def test_list_filters_extensions_and_is_bounded(tmp_path: Path) -> None:
    (tmp_path / "data.csv").write_text("id\n1\n", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("hello", encoding="utf-8")
    (tmp_path / "blocked.exe").write_bytes(b"blocked")

    result = make_adapter(tmp_path).list_entries(
        relative_path="",
        recursive=False,
        max_depth=0,
        max_results=1,
        extensions=["csv"],
    )

    assert [entry.path for entry in result.entries] == ["data.csv"]
    assert result.truncated is False


def test_list_filters_availability_before_applying_limit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "a-remote").mkdir()
    (tmp_path / "z-local").mkdir()
    adapter = make_adapter(tmp_path)
    monkeypatch.setattr(
        adapter,
        "_availability",
        lambda path: "placeholder" if path.name == "a-remote" else "local",
    )

    result = adapter.list_entries(
        relative_path="",
        recursive=False,
        max_depth=0,
        max_results=1,
        extensions=None,
        availability="local",
    )

    assert [entry.path for entry in result.entries] == ["z-local"]
    assert result.truncated is False


def test_recursive_listing_respects_depth(tmp_path: Path) -> None:
    nested = tmp_path / "level1" / "level2"
    nested.mkdir(parents=True)
    (nested / "deep.txt").write_text("deep", encoding="utf-8")

    shallow = make_adapter(tmp_path).list_entries(
        relative_path="",
        recursive=True,
        max_depth=0,
        max_results=20,
        extensions=None,
    )
    deep = make_adapter(tmp_path).list_entries(
        relative_path="",
        recursive=True,
        max_depth=2,
        max_results=20,
        extensions=None,
    )

    assert "level1/level2/deep.txt" not in {entry.path for entry in shallow.entries}
    assert "level1/level2/deep.txt" in {entry.path for entry in deep.entries}


@pytest.mark.parametrize("path", ["../outside.txt", "..\\outside.txt", "C:\\outside.txt"])
def test_path_traversal_and_absolute_paths_are_rejected(tmp_path: Path, path: str) -> None:
    with pytest.raises(PathSecurityError):
        make_adapter(tmp_path).file_info(path)


def test_symlink_is_rejected(tmp_path: Path) -> None:
    target = tmp_path / "target.txt"
    link = tmp_path / "link.txt"
    target.write_text("safe", encoding="utf-8")
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("Symbolic links are unavailable in this environment")

    with pytest.raises(PathSecurityError):
        make_adapter(tmp_path).file_info("link.txt")


def test_junction_classification_is_rejected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    junction = tmp_path / "junction"
    junction.mkdir()
    adapter = make_adapter(tmp_path)
    original = adapter._is_link_or_junction
    monkeypatch.setattr(
        adapter,
        "_is_link_or_junction",
        lambda path: path.name == "junction" or original(path),
    )

    with pytest.raises(PathSecurityError):
        adapter.file_info("junction")


def test_large_and_unsupported_files_are_rejected(tmp_path: Path) -> None:
    (tmp_path / "large.txt").write_text("x" * 20, encoding="utf-8")
    (tmp_path / "data.parquet").write_bytes(b"PAR1")
    adapter = make_adapter(tmp_path, onelake_text_max_bytes=10)

    with pytest.raises(LimitExceededError):
        adapter.read_text("large.txt", None)
    with pytest.raises(UnsupportedFileError):
        adapter.read_text("data.parquet", None)


def test_utf8_and_utf8_bom_are_read(tmp_path: Path) -> None:
    (tmp_path / "utf8.txt").write_text("área", encoding="utf-8")
    (tmp_path / "bom.txt").write_text("texto", encoding="utf-8-sig")
    adapter = make_adapter(tmp_path)

    plain = adapter.read_text("utf8.txt", None)
    bom = adapter.read_text("bom.txt", None)

    assert plain.content == "área"
    assert plain.encoding == "utf-8"
    assert bom.content == "texto"
    assert bom.encoding == "utf-8-sig"


def test_placeholder_is_not_opened(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "offline.txt").write_text("must not read", encoding="utf-8")
    adapter = make_adapter(tmp_path)
    monkeypatch.setattr(adapter, "_availability", lambda _path: "placeholder")

    with pytest.raises(CapabilityUnavailableError):
        adapter.read_text("offline.txt", None)


def test_permission_error_is_safe(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "private.txt"
    target.write_text("private", encoding="utf-8")
    adapter = make_adapter(tmp_path)
    original_open = Path.open

    def denied_open(path: Path, *args: Any, **kwargs: Any) -> Any:
        if path == target:
            raise PermissionError
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", denied_open)

    with pytest.raises(CapabilityUnavailableError):
        adapter.read_text("private.txt", None)


def test_requested_limit_cannot_exceed_configuration(tmp_path: Path) -> None:
    (tmp_path / "small.txt").write_text("small", encoding="utf-8")
    with pytest.raises(LimitExceededError):
        make_adapter(tmp_path, onelake_text_max_bytes=5).read_text("small.txt", 6)


def test_windows_separator_stays_confined(tmp_path: Path) -> None:
    subdir = tmp_path / "folder"
    subdir.mkdir()
    (subdir / "file.txt").write_text("safe", encoding="utf-8")

    if os.name == "nt":
        assert make_adapter(tmp_path).file_info("folder\\file.txt").entry.path == "folder/file.txt"


def test_parquet_inspection_reads_footer_without_rows(tmp_path: Path) -> None:
    target = tmp_path / "synthetic.parquet"
    pq.write_table(
        pa.table({"id": [1, 2], "private_value": ["alpha", "beta"]}),
        target,
    )

    result = make_adapter(tmp_path).inspect_parquet("synthetic.parquet")

    assert result.path == "synthetic.parquet"
    assert result.row_count == 2
    assert result.column_count == 2
    assert [field.name for field in result.schema_fields] == ["id", "private_value"]
    assert "alpha" not in result.model_dump_json()
    assert str(tmp_path) not in result.model_dump_json()


def test_parquet_rejects_corrupt_excessive_and_placeholder_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "corrupt.parquet").write_bytes(b"not parquet")
    oversized = tmp_path / "oversized.parquet"
    oversized.write_bytes(b"PAR1x" + (1025).to_bytes(4, "little") + b"PAR1")
    adapter = make_adapter(tmp_path, onelake_parquet_max_footer_bytes=1024)

    with pytest.raises(UnsupportedFileError):
        adapter.inspect_parquet("corrupt.parquet")
    with pytest.raises(LimitExceededError):
        adapter.inspect_parquet("oversized.parquet")

    monkeypatch.setattr(adapter, "_availability", lambda _path: "placeholder")
    with pytest.raises(CapabilityUnavailableError):
        adapter.inspect_parquet("oversized.parquet")


@pytest.mark.parametrize("path", ["../outside.parquet", "C:\\outside.parquet"])
def test_parquet_and_delta_inspection_reject_unsafe_paths(tmp_path: Path, path: str) -> None:
    adapter = make_adapter(tmp_path)
    with pytest.raises(PathSecurityError):
        adapter.inspect_parquet(path)
    with pytest.raises(PathSecurityError):
        adapter.inspect_delta(path)


def test_delta_inspection_reads_log_metadata_without_rows(tmp_path: Path) -> None:
    target = tmp_path / "synthetic_delta"
    make_synthetic_delta(target)

    result = make_adapter(tmp_path).inspect_delta("synthetic_delta")

    assert result.path == "synthetic_delta"
    assert result.version == 0
    assert result.active_file_count == 1
    assert [field.name for field in result.schema_fields] == ["id", "private_value"]
    assert "alpha" not in result.model_dump_json()
    assert str(tmp_path) not in result.model_dump_json()


def test_delta_rejects_non_table_log_limit_and_placeholder_metadata(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(UnsupportedFileError):
        make_adapter(tmp_path).inspect_delta("plain")

    target = tmp_path / "bounded"
    log = target / "_delta_log"
    log.mkdir(parents=True)
    (log / "one.json").write_text("{}", encoding="utf-8")
    (log / "two.json").write_text("{}", encoding="utf-8")
    bounded = make_adapter(tmp_path, onelake_delta_max_log_entries=1)
    with pytest.raises(LimitExceededError):
        bounded.inspect_delta("bounded")

    local = make_adapter(tmp_path)
    monkeypatch.setattr(
        local,
        "_availability",
        lambda path: "placeholder" if path.name == "one.json" else "local",
    )
    with pytest.raises(CapabilityUnavailableError):
        local.inspect_delta("bounded")
