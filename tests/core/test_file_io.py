from pathlib import Path

import pytest

from gogo.core.file_io import FileBusyError, file_lock


def test_lock_is_free_as_soon_as_it_is_released(tmp_path: Path) -> None:
    resource = tmp_path / "resource"
    with (
        file_lock(resource, timeout=0),
        pytest.raises(FileBusyError),
        file_lock(resource, timeout=0),
    ):
        pass
    with file_lock(resource, timeout=0):
        pass
