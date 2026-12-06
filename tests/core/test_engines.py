from pathlib import Path

import pytest
from godotkit.engine import GodotVersion, ReleaseNotFoundError

from gogo.core import engines
from gogo.core.config import config
from gogo.core.file_io import FileBusyError

NET_4_3 = GodotVersion(4, 3, csharp_enabled=True)


@pytest.fixture
def versions_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(engines.paths, "versions_dir", lambda: tmp_path)
    return tmp_path


def test_list_installed_keys_by_canonical_name(versions_dir: Path) -> None:
    (versions_dir / "4.3.stable.mono").mkdir()
    (versions_dir / "4.4.rc2").mkdir()
    (versions_dir / "not a version").mkdir()

    assert engines.list_installed() == {
        "4.4.rc2": versions_dir / "4.4.rc2",
        "4.3.stable.mono": versions_dir / "4.3.stable.mono",
    }
    assert engines.install_dir(NET_4_3) == versions_dir / "4.3.stable.mono"


def test_find_asset_refreshes_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, bool]] = []

    class StaleFetcher:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def find_asset(self, version):
            if not calls:
                raise ReleaseNotFoundError("stale cache")
            return "asset"

        def fetch_releases(self, **kwargs):
            calls.append(kwargs)

    monkeypatch.setattr(engines, "fetcher", StaleFetcher)

    assert engines.find_asset(NET_4_3) == "asset"
    assert calls == [{"stable_only": False, "refresh_cache": True}]


@pytest.fixture
def library(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data = tmp_path / "data"
    monkeypatch.setattr(engines.paths, "data_dir", lambda: data)
    monkeypatch.setattr(config, "config_path", None)
    monkeypatch.setattr(config, "user_config", None)
    config.set_config_file(data / "config.json")
    root = engines.paths.versions_dir()
    install = root / str(NET_4_3)
    install.mkdir(parents=True)
    (install / "binary").write_bytes(b"Godot")
    (root / "unmanaged.txt").touch()
    engines.set_default(install)

    def find_binary(folder: Path) -> Path | None:
        binary = folder / "binary"
        return binary if binary.is_file() else None

    monkeypatch.setattr(engines.utils, "find_binary", find_binary)
    return root


@pytest.mark.parametrize("move", [True, False])
def test_change_installation_folder(library: Path, tmp_path: Path, move: bool) -> None:
    destination = tmp_path / "new"
    version = str(NET_4_3)

    assert (
        engines.change_installation_folder(
            library, destination, engines.list_installed(), move, {}, lambda *_: None
        )
        == []
    )

    config.reload()
    assert engines.paths.versions_dir() == destination
    assert engines.install_dir(NET_4_3) == destination / version
    assert (library / "unmanaged.txt").is_file()
    if move:
        assert engines.get_default() == destination / version
        assert (destination / version / "binary").read_bytes() == b"Godot"
        assert not (library / version).exists()
    else:
        assert engines.get_default() is None
        assert list(destination.iterdir()) == []
        assert (library / version / "binary").is_file()


@pytest.mark.parametrize("failed_step", ["copy", "save"])
def test_failed_folder_change_keeps_old_installation(
    library: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failed_step: str
) -> None:
    destination = tmp_path / "new"

    def fail(*args, **kwargs):
        raise OSError("simulated failure")

    if failed_step == "copy":
        monkeypatch.setattr(engines.shutil, "copytree", fail)
    else:
        monkeypatch.setattr(config, "save", fail)

    with pytest.raises(OSError, match="simulated failure"):
        engines.change_installation_folder(
            library, destination, engines.list_installed(), True, {}, lambda *_: None
        )

    assert engines.paths.versions_dir() == library
    assert engines.get_default() == library / str(NET_4_3)
    assert (library / str(NET_4_3) / "binary").is_file()
    assert list(destination.iterdir()) == []


def test_rejects_nonempty_or_overlapping_destination(
    library: Path, tmp_path: Path
) -> None:
    destination = tmp_path / "nonempty"
    destination.mkdir()
    (destination / "keep.txt").touch()

    with pytest.raises(ValueError, match="empty folder"):
        engines.installation_destination(library, destination)
    for overlapping in (library.parent, library / "child"):
        with pytest.raises(ValueError, match="outside"):
            engines.installation_destination(library, overlapping)


def test_engine_operations_fail_fast_when_busy(library: Path) -> None:
    with (
        engines._installations_lock(),
        pytest.raises(FileBusyError, match="Godot installations are busy"),
    ):
        engines.set_default(library / str(NET_4_3))
