import math

import pytest
from godotkit.engine import GodotVersion

from gogo.ui.graphics.version_color import version_srgb


def _srgb(text: str) -> tuple[float, float, float]:
    return version_srgb(GodotVersion.parse(text))


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        ("3.6", (0.6883, 0.6173, 0.8981)),
        ("4.3", (0.1795, 0.5637, 0.7501)),
        ("4.3.1", (0.6942, 0.3400, 0.4863)),
        ("4.4-beta1", (0.3795, 0.5708, 0.8326)),
        ("4.10", (0.2114, 0.7437, 0.8144)),
        ("5.0", (0.1231, 0.7155, 0.5899)),
    ],
)
def test_version_colour_is_stable(version: str, expected: tuple) -> None:
    assert _srgb(version) == pytest.approx(expected, abs=1e-3)


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("4.3", "4.3.1"),
        ("4.3", "4.4"),
        ("4.4-rc1", "4.4-rc2"),
        ("4.4-rc2", "4.4"),
        ("4.10", "5.0"),
    ],
)
def test_neighbouring_releases_look_different(a: str, b: str) -> None:
    assert math.dist(_srgb(a), _srgb(b)) > 0.1
