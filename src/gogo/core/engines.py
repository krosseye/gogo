import logging
import shutil
import stat
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from godotkit.engine import (
    GodotAsset,
    GodotFetcher,
    GodotVersion,
    ReleaseNotFoundError,
    utils,
)
from PySide6.QtCore import QLockFile

from gogo.core import paths
from gogo.core.config import config

Progress = Callable[[str, int, int | None], None]

logger = logging.getLogger(__name__)


def fetcher() -> GodotFetcher:
    """A release fetcher that keeps its cache in gogo's cache folder."""
    return GodotFetcher(cache_dir=paths.cache_dir())


def list_installed(*, strict: bool = False) -> dict[str, Path]:
    """Installed versions, newest first, keyed by `str(version)`."""
    versions_dir = paths.versions_dir()
    if not versions_dir.is_dir():
        return {}

    versions = []
    try:
        for folder in versions_dir.iterdir():
            if not folder.is_dir():
                continue
            try:
                versions.append((GodotVersion.parse(folder.name), folder))
            except ValueError:
                logger.warning("Could not parse version from folder %r", folder.name)
    except OSError as e:
        if strict:
            raise
        logger.error("Error listing installed versions: %s", e)
        return {}

    versions.sort(key=lambda v: v[0], reverse=True)
    return {str(version): path for version, path in versions}


def get_default() -> Path | None:
    """Return the default engine in the active installations folder."""
    version = config.get("default_engine_version") if config.has_config() else None
    if not isinstance(version, str) or not version:
        return None
    try:
        version = str(GodotVersion.parse(version))
    except ValueError:
        return None
    directory = paths.versions_dir() / version
    return directory if directory.is_dir() else list_installed().get(version)


def set_default(engine_dir: Path) -> None:
    """Set the default to an engine in the active installations folder."""
    with _installations_lock():
        version = str(GodotVersion.parse(engine_dir.name))
        if list_installed().get(version) != engine_dir:
            raise ValueError(
                "This engine is no longer in the active installations folder."
            )
        config.save({"default_engine_version": version})


@contextmanager
def _installations_lock() -> Iterator[None]:
    lock_path = paths.data_dir() / "engine-installations.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(lock_path))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        raise OSError(
            "Godot installations are busy. Try again when the current operation finishes."
        )
    try:
        config.reload()
        yield
    finally:
        lock.unlock()


def uninstall(engine_dir: Path) -> None:
    """Remove an engine from the active installations folder."""
    with _installations_lock():
        if (
            engine_dir not in list_installed().values()
            or engine_dir.is_symlink()
            or engine_dir.resolve() != paths.versions_dir().resolve() / engine_dir.name
        ):
            raise ValueError(
                "This engine is no longer in the active installations folder."
            )
        shutil.rmtree(engine_dir)


def installation_destination(source: Path, destination: Path) -> Path:
    """Resolve and validate a new installations folder."""
    source = source.resolve()
    destination = destination.expanduser().resolve()
    if destination == source:
        return destination
    if destination.is_relative_to(source) or source.is_relative_to(destination):
        raise ValueError(
            "Choose a folder outside the current Godot installations folder."
        )
    if destination.exists() and (
        not destination.is_dir() or any(destination.iterdir())
    ):
        raise ValueError("Choose an empty folder for Godot installations.")
    return destination


def _copy_installation(source: Path, destination: Path) -> None:
    def check_links(folder: str, names: list[str]) -> list[str]:
        for name in names:
            entry = Path(folder) / name
            if entry.is_symlink():
                if entry.readlink().is_absolute() or not entry.resolve().is_relative_to(
                    source
                ):
                    raise ValueError(
                        f"{entry} links outside its installation when moved."
                    )
            elif (
                getattr(entry.lstat(), "st_file_attributes", 0)
                & stat.FILE_ATTRIBUTE_REPARSE_POINT
            ):
                raise ValueError(
                    f"{entry} is a filesystem reparse point and cannot be moved."
                )
        return []

    if utils.find_binary(source) is None:
        raise ValueError(f"No Godot executable found in {source}.")
    shutil.copytree(source, destination, symlinks=True, ignore=check_links)
    if utils.find_binary(destination) is None:
        raise OSError(f"Could not verify the copied Godot executable in {destination}.")


def change_installation_folder(
    source: Path,
    destination: Path,
    installed: dict[str, Path],
    move: bool,
    settings: dict[str, Any],
    progress: Callable[[str, int, int], None],
) -> list[Path]:
    """Switch folders after copying successfully. Return old copies needing cleanup."""
    with _installations_lock():
        if (
            paths.versions_dir().resolve() != source
            or list_installed(strict=True) != installed
        ):
            raise ValueError(
                "The installed engines changed. Review the folder change and try again."
            )
        destination = installation_destination(source, destination)
        if destination == source:
            config.save({**settings, "engine_install_path": str(source)})
            return []

        copies = installed if move else {}
        default = get_default() if copies else None
        default_version = next(
            (version for version, path in copies.items() if path == default), None
        )
        destination.mkdir(parents=True, exist_ok=True)

        promoted: list[Path] = []
        try:
            with TemporaryDirectory(
                prefix=".gogo-transfer-", dir=destination
            ) as staging:
                staging_dir = Path(staging)
                for index, (version, path) in enumerate(copies.items()):
                    if path.resolve() != source / path.name or path.is_symlink():
                        raise ValueError(
                            f"{path} links to another folder and cannot be moved."
                        )
                    progress(f"Copying Godot {version}…", index, len(copies))
                    _copy_installation(path, staging_dir / path.name)

                if set(destination.iterdir()) != {staging_dir}:
                    raise ValueError("The new installations folder is no longer empty.")

                for path in copies.values():
                    staged_install = staging_dir / path.name
                    target = destination / path.name
                    if (
                        staged_install.resolve() != staged_install
                        or target.resolve() != target
                        or target.exists()
                    ):
                        raise OSError(
                            "An installation path changed during the transfer."
                        )
                    staged_install.rename(target)
                    promoted.append(target)
            config.save(
                {
                    **settings,
                    "engine_install_path": str(destination),
                    "default_engine_version": default_version,
                }
            )
        except Exception as error:
            cleanup_errors = []
            for target in promoted:
                try:
                    if target.is_symlink() or target.resolve() != target:
                        raise OSError("The copied installation path changed.")
                    shutil.rmtree(target)
                except OSError as cleanup_error:
                    cleanup_errors.append(f"{target}: {cleanup_error}")
            if cleanup_errors:
                raise OSError(
                    f"{error}\n\nCould not clean up the destination:\n"
                    + "\n".join(cleanup_errors)
                ) from error
            raise

        leftovers = []
        if copies:
            progress("Removing old engine copies…", len(copies), len(copies))
        for path in copies.values():
            try:
                if path.resolve() != source / path.name or path.is_symlink():
                    raise OSError("The original installation path changed.")
                shutil.rmtree(path)
            except OSError:
                logger.exception("Could not remove the old installation at %s", path)
                leftovers.append(path)
        return leftovers


def install_dir(version: GodotVersion) -> Path:
    """Where `version` is (or would be) installed."""
    return paths.versions_dir() / str(version)


def find_asset(version: GodotVersion) -> GodotAsset:
    """The download of `version` for this machine (network).

    Retries once with a fresh release list, for releases newer than the cache.

    Raises:
        ReleaseNotFoundError: If no release matches `version`.
        AssetNotFoundError: If the release has no build for this machine.
    """
    with fetcher() as f:
        try:
            return f.find_asset(version)
        except ReleaseNotFoundError:
            f.fetch_releases(stable_only=False, refresh_cache=True)
            return f.find_asset(version)


def install(
    version: GodotVersion,
    *,
    target: Path | None = None,
    overwrite: bool = False,
    progress: Progress | None = None,
    cancel: Callable[[], bool] | None = None,
) -> Path:
    """Download and install `version` for this machine; returns its folder.

    `target` overrides the folder; gogo doesn't track installs made there.

    `progress(phase, done, total)` and `cancel()` are passed to godotkit's
    `download_and_extract`.

    Raises:
        ReleaseNotFoundError, AssetNotFoundError: If there is no such download.
        FileExistsError: If it's installed and `overwrite` is False.
        DownloadCancelled: If `cancel()` returned True.
        DownloadError, ExtractError: If the download or extraction failed
            (`ChecksumError`, a `DownloadError`, if it failed verification).
    """
    with _installations_lock():
        asset = find_asset(version)
        target = target or install_dir(version)
        utils.download_and_extract(
            asset.url,
            target,
            overwrite=overwrite,
            progress_callback=progress,
            cancel=cancel,
            sha512=asset.sha512,
        )
        return target
