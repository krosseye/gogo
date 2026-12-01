import hashlib
import math

from godotkit.engine import GodotVersion
from PySide6.QtGui import QColor

_CHANNELS = ("dev", "alpha", "beta", "rc", "stable")
# Reserve 25 positions per prerelease channel and one for the stable release.
_CHANNEL_STRIDE = 25
_PATCH_STRIDE = (_CHANNELS.index("stable") * _CHANNEL_STRIDE) + 1
# Offset two-digit minors so versions such as 4.10 and 5.0 get different indices.
_MINOR_OVERFLOW_STRIDE = 1000

# These steps were tuned to spread nearby releases across hue, lightness and chroma.
# Each coordinate wraps back into [0, 1) after applying both steps.
_RELEASE_SERIES_STEP = (0.6900965163821925, 0.9132048607718847, 0.6257100260425198)
_RELEASE_STEP = (0.3597700499704301, 0.7702179613327772, 0.4253888211399532)

_MIN_LIGHTNESS = 0.56
_MAX_LIGHTNESS = 0.76
_MIN_YELLOW_LIGHTNESS = 0.72
_MIN_CHROMA = 0.10
_MAX_CHROMA = 0.16


def version_to_qcolor(version: GodotVersion) -> QColor:
    """Return a consistent colour for a Godot release.

    Standard and C# builds of the same release share a colour.
    """
    return QColor.fromRgbF(*version_srgb(version))


def string_to_qcolor(text: str) -> QColor:
    """Return the release colour for version text or a hash-based colour for other text."""
    return QColor.fromRgbF(*string_srgb(text))


def version_srgb(version: GodotVersion) -> tuple[float, float, float]:
    """Return the release colour as sRGB components in [0, 1]."""
    return _palette_to_srgb(*_version_palette_coordinates(version))


def string_srgb(text: str) -> tuple[float, float, float]:
    """Return the colour for text as sRGB components in [0, 1]."""
    try:
        version = GodotVersion.parse(text)
    except ValueError:
        digest = hashlib.md5(text.encode()).digest()
        return _palette_to_srgb(
            hue_fraction=int.from_bytes(digest[0:4], "big") / 2**32,
            lightness_fraction=int.from_bytes(digest[4:8], "big") / 2**32,
            chroma_fraction=int.from_bytes(digest[8:12], "big") / 2**32,
        )
    return version_srgb(version)


def _version_palette_coordinates(
    version: GodotVersion,
) -> tuple[float, float, float]:
    """Map a release to fractional hue, lightness and chroma coordinates."""
    series_index = (
        version.major * 10
        + version.minor
        + _MINOR_OVERFLOW_STRIDE * (version.minor // 10)
    )
    channel_index = _CHANNELS.index(version.channel)
    release_index = (
        version.patch * _PATCH_STRIDE
        + channel_index * _CHANNEL_STRIDE
        + version.channel_num
    )
    hue, lightness, chroma = (
        (series_index * series_step + release_index * release_step) % 1.0
        for series_step, release_step in zip(_RELEASE_SERIES_STEP, _RELEASE_STEP)
    )
    return hue, lightness, chroma


def _palette_to_srgb(
    hue_fraction: float, lightness_fraction: float, chroma_fraction: float
) -> tuple[float, float, float]:
    """Fit the palette coordinates to the OKLCH ranges and convert to sRGB."""
    hue_degrees = 360.0 * hue_fraction
    distance_from_yellow = abs((hue_degrees - 97.5 + 180) % 360 - 180)
    yellow_weight = min(1.0, max(0.0, (37.5 - distance_from_yellow) / 15))
    min_lightness = _MIN_LIGHTNESS + (_MIN_YELLOW_LIGHTNESS - _MIN_LIGHTNESS) * (
        yellow_weight
    )
    max_lightness = max(_MAX_LIGHTNESS, min_lightness + 0.04)
    lightness = min_lightness + (max_lightness - min_lightness) * lightness_fraction

    max_chroma = min(_MAX_CHROMA, _max_srgb_chroma(lightness, hue_degrees))
    min_chroma = min(_MIN_CHROMA, max_chroma)
    chroma = min_chroma + (max_chroma - min_chroma) * chroma_fraction
    red, green, blue = _oklch_to_linear_srgb(lightness, chroma, hue_degrees)
    return _encode_srgb(red), _encode_srgb(green), _encode_srgb(blue)


def _oklch_to_linear_srgb(
    lightness: float, chroma: float, hue_degrees: float
) -> tuple[float, float, float]:
    """Convert OKLCH to linear sRGB, retaining out-of-gamut components."""
    hue_radians = math.radians(hue_degrees)
    oklab_a = chroma * math.cos(hue_radians)
    oklab_b = chroma * math.sin(hue_radians)
    l = (lightness + 0.3963377774 * oklab_a + 0.2158037573 * oklab_b) ** 3
    m = (lightness - 0.1055613458 * oklab_a - 0.0638541728 * oklab_b) ** 3
    s = (lightness - 0.0894841775 * oklab_a - 1.2914855480 * oklab_b) ** 3
    return (
        4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
        -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
        -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s,
    )


def _max_srgb_chroma(lightness: float, hue_degrees: float) -> float:
    """Use bisection to find the sRGB chroma limit at a fixed lightness and hue."""
    lower, upper = 0.0, 0.4
    for _ in range(24):
        candidate = (lower + upper) / 2
        rgb = _oklch_to_linear_srgb(lightness, candidate, hue_degrees)
        if all(-1e-6 <= component <= 1 + 1e-6 for component in rgb):
            lower = candidate
        else:
            upper = candidate
    return lower


def _encode_srgb(component: float) -> float:
    """Clamp a linear component to [0, 1] and apply the sRGB transfer curve."""
    component = min(1.0, max(0.0, component))
    if component <= 0.0031308:
        return 12.92 * component
    return 1.055 * component ** (1 / 2.4) - 0.055
