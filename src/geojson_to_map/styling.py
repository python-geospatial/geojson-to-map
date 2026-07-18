"""Color, classification and legend helpers for geojson-to-map.

This module keeps all the "how should features look" logic in one place so the
renderer in :mod:`geojson_to_map.render` can stay focused on assembling the
Folium map. Classification degrades gracefully: it uses :mod:`mapclassify` when
it is installed, and falls back to NumPy quantiles / equal-interval binning when
it is not.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from branca.element import MacroElement, Template

# Colour used for features whose ``color_by`` value is missing (NaN / None).
NO_DATA_COLOR = "#bdbdbd"
DEFAULT_FILL_COLOR = "#3186cc"

# A qualitative palette (Tableau/D3 "category20" flavour) for categorical maps.
_QUALITATIVE = [
    "#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd",
    "#8c564b", "#e377c2", "#7f7f7f", "#bcbd22", "#17becf",
    "#aec7e8", "#ffbb78", "#98df8a", "#ff9896", "#c5b0d5",
    "#c49c94", "#f7b6d2", "#c7c7c7", "#dbdb8d", "#9edae5",
]

# Anchor stops for a self-contained "viridis" fallback (used only when neither
# matplotlib nor branca can resolve the requested colormap by name).
_VIRIDIS_ANCHORS = [
    (0.0, (68, 1, 84)),
    (0.25, (59, 82, 139)),
    (0.5, (33, 145, 140)),
    (0.75, (94, 201, 98)),
    (1.0, (253, 231, 37)),
]

# Map friendly scheme names to mapclassify classifier names.
_SCHEME_ALIASES = {
    "quantiles": "Quantiles",
    "quantile": "Quantiles",
    "equal_interval": "EqualInterval",
    "equalinterval": "EqualInterval",
    "equal": "EqualInterval",
    "fisher_jenks": "FisherJenks",
    "fisherjenks": "FisherJenks",
    "jenks": "NaturalBreaks",
    "natural_breaks": "NaturalBreaks",
    "naturalbreaks": "NaturalBreaks",
}

VALID_SCHEMES = ("quantiles", "equal_interval", "fisher_jenks", "natural_breaks")


def _normalize_hex(color: str) -> str:
    """Return a 6-digit ``#rrggbb`` string, dropping any alpha channel."""
    if isinstance(color, str) and color.startswith("#") and len(color) >= 7:
        return color[:7]
    return color


def _interp_viridis(t: float) -> str:
    """Interpolate the built-in viridis anchor stops at position ``t`` in [0, 1]."""
    t = min(1.0, max(0.0, float(t)))
    for (t0, c0), (t1, c1) in zip(_VIRIDIS_ANCHORS, _VIRIDIS_ANCHORS[1:], strict=False):
        if t0 <= t <= t1:
            span = t1 - t0 or 1.0
            frac = (t - t0) / span
            rgb = tuple(round(a + (b - a) * frac) for a, b in zip(c0, c1, strict=True))
            return "#{:02x}{:02x}{:02x}".format(*rgb)
    return "#{:02x}{:02x}{:02x}".format(*_VIRIDIS_ANCHORS[-1][1])


def sample_colors(cmap: str, k: int) -> list[str]:
    """Sample ``k`` evenly spaced hex colors from a named colormap.

    Resolution order: matplotlib (if installed) → branca's linear colormaps →
    a self-contained viridis fallback. This keeps geojson-to-map usable even in
    a minimal install where matplotlib is absent.
    """
    k = max(1, int(k))
    fractions = [i / (k - 1) if k > 1 else 0.0 for i in range(k)]

    # 1. matplotlib, if available (gives exact, well-known colormaps).
    try:
        import matplotlib
        from matplotlib.colors import to_hex

        mpl_cmap = matplotlib.colormaps[cmap]
        return [_normalize_hex(to_hex(mpl_cmap(f))) for f in fractions]
    except Exception:
        pass

    # 2. branca's bundled linear colormaps (branca is a hard dependency).
    try:
        import branca.colormap as bcm

        linear = bcm.linear
        colormap = getattr(linear, cmap, None)
        if colormap is None:
            wanted = cmap.lower()
            for name in dir(linear):
                lowered = name.lower()
                if lowered == wanted or lowered.startswith(wanted + "_"):
                    colormap = getattr(linear, name)
                    break
        if colormap is not None:
            return [_normalize_hex(colormap(f)) for f in fractions]
    except Exception:
        pass

    # 3. Self-contained fallback.
    return [_interp_viridis(f) for f in fractions]


def categorical_palette(n: int) -> list[str]:
    """Return ``n`` distinct qualitative colors, cycling the base palette."""
    return [_QUALITATIVE[i % len(_QUALITATIVE)] for i in range(max(1, n))]


@dataclass
class ColorResult:
    """Per-feature colors plus the legend entries that describe them."""

    colors: pd.Series
    legend_entries: list[tuple[str, str]] = field(default_factory=list)
    is_categorical: bool = False


def _classify_bins(values: np.ndarray, scheme: str, k: int) -> list[float]:
    """Return the ``k`` upper bin edges for ``values`` under ``scheme``.

    Uses mapclassify when available; otherwise falls back to NumPy quantiles or
    equal-interval binning (fisher-jenks / natural-breaks fall back to quantiles).
    """
    scheme_key = scheme.lower().replace("-", "_").replace(" ", "_")
    if scheme_key not in _SCHEME_ALIASES:
        raise ValueError(
            f"Unknown scheme {scheme!r}. Choose one of: {', '.join(VALID_SCHEMES)}."
        )

    finite = values[np.isfinite(values)]
    if finite.size == 0:
        raise ValueError("Column selected for --color-by has no finite numeric values.")

    unique_count = np.unique(finite).size
    effective_k = max(1, min(k, unique_count))

    # Preferred path: mapclassify (optional dependency).
    try:
        import mapclassify

        classifier = mapclassify.classify(
            finite, _SCHEME_ALIASES[scheme_key], k=effective_k
        )
        return [float(b) for b in classifier.bins]
    except Exception:
        pass

    # NumPy fallbacks.
    if scheme_key in ("equal_interval", "equalinterval", "equal"):
        edges = np.linspace(finite.min(), finite.max(), effective_k + 1)
    else:  # quantiles and everything else fall back to quantiles.
        qs = np.linspace(0.0, 1.0, effective_k + 1)
        edges = np.quantile(finite, qs)
    upper = np.asarray(edges[1:], dtype=float)
    # De-duplicate degenerate edges while keeping order.
    deduped: list[float] = []
    for value in upper:
        if not deduped or value > deduped[-1]:
            deduped.append(float(value))
    return deduped or [float(finite.max())]


def graduated_colors(
    values: pd.Series, scheme: str, k: int, cmap: str
) -> ColorResult:
    """Build a graduated (choropleth-style) color mapping for numeric ``values``."""
    numeric = pd.to_numeric(values, errors="coerce")
    array = numeric.to_numpy(dtype="float64")
    bins = _classify_bins(array, scheme, k)
    palette = sample_colors(cmap, len(bins))

    edges = np.asarray(bins, dtype="float64")
    colors: list[str] = []
    for value in array:
        if not np.isfinite(value):
            colors.append(NO_DATA_COLOR)
            continue
        idx = int(np.searchsorted(edges, value, side="left"))
        idx = min(idx, len(palette) - 1)
        colors.append(palette[idx])

    finite = array[np.isfinite(array)]
    low = float(finite.min())
    legend_entries: list[tuple[str, str]] = []
    lower = low
    for upper, color in zip(bins, palette, strict=True):
        legend_entries.append((f"{lower:g} – {upper:g}", color))
        lower = upper
    if np.isnan(array).any():
        legend_entries.append(("No data", NO_DATA_COLOR))

    return ColorResult(
        colors=pd.Series(colors, index=values.index),
        legend_entries=legend_entries,
        is_categorical=False,
    )


def categorical_colors(values: pd.Series) -> ColorResult:
    """Build a categorical color mapping (one distinct color per category)."""
    categories = [c for c in pd.unique(values.dropna())]
    categories.sort(key=lambda c: str(c))
    palette = categorical_palette(len(categories))
    lookup = dict(zip(categories, palette, strict=True))

    colors = values.map(lambda v: lookup.get(v, NO_DATA_COLOR) if pd.notna(v) else NO_DATA_COLOR)
    legend_entries = [(str(cat), lookup[cat]) for cat in categories]
    if values.isna().any():
        legend_entries.append(("No data", NO_DATA_COLOR))

    return ColorResult(
        colors=pd.Series(colors, index=values.index),
        legend_entries=legend_entries,
        is_categorical=True,
    )


class Legend(MacroElement):
    """A small floating legend rendered as an HTML div in a map corner."""

    def __init__(self, title: str, entries: list[tuple[str, str]]) -> None:
        super().__init__()
        self._name = "Legend"
        rows = "".join(
            (
                '<div style="display:flex;align-items:center;margin:2px 0;">'
                f'<span style="display:inline-block;width:14px;height:14px;'
                f"background:{color};border:1px solid #999;margin-right:6px;"
                'border-radius:2px;"></span>'
                f'<span style="font-size:12px;color:#222;">{label}</span>'
                "</div>"
            )
            for label, color in entries
        )
        div = (
            '<div style="position:fixed;bottom:28px;right:12px;z-index:9999;'
            "background:rgba(255,255,255,0.92);padding:10px 12px;border-radius:6px;"
            'box-shadow:0 1px 4px rgba(0,0,0,0.3);max-height:45%;overflow:auto;">'
            f'<div style="font-weight:600;font-size:13px;margin-bottom:6px;'
            f'color:#111;">{title}</div>{rows}</div>'
        )
        self._template = Template(
            "{% macro html(this, kwargs) %}" + div + "{% endmacro %}"
        )


class PromoAttribution(MacroElement):
    """Discreet 'Made with python-geospatial.com' badge in the bottom-left corner."""

    _HTML = (
        '<div style="position:fixed;bottom:6px;left:6px;z-index:9998;'
        "background:rgba(255,255,255,0.82);padding:3px 8px;border-radius:4px;"
        'font-size:11px;font-family:sans-serif;color:#555;">'
        'Made with <a href="https://python-geospatial.com" target="_blank" '
        'rel="noopener" style="color:#2b6cb0;text-decoration:none;">'
        "python-geospatial.com</a></div>"
    )

    def __init__(self) -> None:
        super().__init__()
        self._name = "PromoAttribution"
        self._template = Template(
            "{% macro html(this, kwargs) %}" + self._HTML + "{% endmacro %}"
        )


class TitleBanner(MacroElement):
    """A centered title banner across the top of the map."""

    def __init__(self, title: str) -> None:
        super().__init__()
        self._name = "TitleBanner"
        div = (
            '<div style="position:fixed;top:10px;left:50%;transform:translateX(-50%);'
            "z-index:9999;background:rgba(255,255,255,0.92);padding:6px 16px;"
            "border-radius:6px;box-shadow:0 1px 4px rgba(0,0,0,0.3);font-size:15px;"
            f'font-weight:600;color:#111;font-family:sans-serif;">{title}</div>'
        )
        self._template = Template(
            "{% macro html(this, kwargs) %}" + div + "{% endmacro %}"
        )
