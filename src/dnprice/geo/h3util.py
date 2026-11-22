"""Optional H3 resolution-9 cell id. Returns None when the `h3` package is not installed.

`h3` is not a project dependency (plan.md 3.4 lists `h3_r9` as a feature, but nothing else needs
it yet). Install it with `uv pip install h3` where the cell id is wanted; without it every
`h3_r9` stays None and the rest of the pipeline is unaffected.
"""

from typing import Any

try:  # pragma: no cover - depends on the environment
    import h3 as _h3  # type: ignore[import-not-found,unused-ignore]
except ImportError:  # pragma: no cover
    _h3 = None

H3_RESOLUTION = 9


def h3_available() -> bool:
    return _h3 is not None


def h3_r9(lat: float, lon: float) -> str | None:
    if _h3 is None:
        return None
    h3: Any = _h3  # v4 and v3 have different function names
    if hasattr(h3, "latlng_to_cell"):
        return str(h3.latlng_to_cell(lat, lon, H3_RESOLUTION))
    return str(h3.geo_to_h3(lat, lon, H3_RESOLUTION))
