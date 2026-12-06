from pathlib import Path

from gogo.core.config import Config


def test_save_merges_with_changes_from_another_instance(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    first, second = Config(), Config()
    first.set_config_file(path)
    second.set_config_file(path)

    second.save({"font_size": 14})
    first.save({"theme": "Fusion"})

    assert first["font_size"] == 14
    assert first["theme"] == "Fusion"
