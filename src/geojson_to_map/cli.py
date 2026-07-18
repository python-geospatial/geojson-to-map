"""Command-line interface for geojson-to-map.

Example
-------
    geojson-to-map parcels.geojson -o parcels_map.html \\
        --color-by assessed_value --scheme quantiles -k 6 --tiles "CartoDB positron"
"""

from __future__ import annotations

import webbrowser
from pathlib import Path

import click
from rich.console import Console

from geojson_to_map import __version__
from geojson_to_map.render import MissingCRSError, build_map_from_file
from geojson_to_map.styling import VALID_SCHEMES

console = Console()
err_console = Console(stderr=True)


def _split_fields(value: str | None) -> list[str] | None:
    """Parse a comma-separated ``--*-fields`` option into a list, or None."""
    if value is None:
        return None
    fields = [part.strip() for part in value.split(",") if part.strip()]
    return fields or None


@click.command(context_settings={"help_option_names": ["-h", "--help"]})
@click.argument("input_path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "-o",
    "--output",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Output HTML path (default: <input stem>_map.html).",
)
@click.option("--color-by", default=None, help="Attribute column to color features by.")
@click.option(
    "--scheme",
    type=click.Choice(VALID_SCHEMES, case_sensitive=False),
    default="quantiles",
    show_default=True,
    help="Classification scheme for numeric --color-by columns.",
)
@click.option("-k", "k", type=int, default=5, show_default=True, help="Number of classes.")
@click.option("--cmap", default="viridis", show_default=True, help="Colormap name.")
@click.option(
    "--tiles",
    default="CartoDB positron",
    show_default=True,
    help="Leaflet basemap tiles (e.g. 'OpenStreetMap', 'CartoDB positron').",
)
@click.option("--title", default=None, help="Optional title banner shown on the map.")
@click.option("--popup-fields", default=None, help="Comma-separated fields for click popups.")
@click.option("--tooltip-fields", default=None, help="Comma-separated fields for hover tooltips.")
@click.option(
    "--open/--no-open",
    "open_browser",
    default=False,
    help="Open the map in a browser when done.",
)
@click.version_option(__version__, "-V", "--version", prog_name="geojson-to-map")
def main(
    input_path: Path,
    output: Path | None,
    color_by: str | None,
    scheme: str,
    k: int,
    cmap: str,
    tiles: str,
    title: str | None,
    popup_fields: str | None,
    tooltip_fields: str | None,
    open_browser: bool,
) -> None:
    """Convert INPUT_PATH (GeoJSON/GeoPackage/GeoParquet/Shapefile) to an interactive HTML map."""
    out_path = output or input_path.with_name(f"{input_path.stem}_map.html")

    try:
        fmap = build_map_from_file(
            input_path,
            color_by=color_by,
            scheme=scheme.lower(),
            k=k,
            cmap=cmap,
            tiles=tiles,
            title=title,
            popup_fields=_split_fields(popup_fields),
            tooltip_fields=_split_fields(tooltip_fields),
        )
        out_path.parent.mkdir(parents=True, exist_ok=True)
        fmap.save(str(out_path))
    except MissingCRSError as exc:
        err_console.print(f"[bold red]CRS error:[/bold red] {exc}")
        raise SystemExit(2) from exc
    except (FileNotFoundError, ValueError) as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise SystemExit(1) from exc

    count = getattr(fmap, "_gtm_feature_count", "?")
    bounds = getattr(fmap, "_gtm_bounds", None)
    kind = getattr(fmap, "_gtm_geometry_kind", "features")

    console.print(f"[bold green]✓[/bold green] Wrote [bold]{out_path}[/bold]")
    console.print(f"  Features : {count} ({kind})")
    if bounds is not None:
        minx, miny, maxx, maxy = bounds
        console.print(
            f"  Bounds   : lon {minx:.5f} → {maxx:.5f}, lat {miny:.5f} → {maxy:.5f} (EPSG:4326)"
        )
    if color_by:
        console.print(f"  Colored  : by [italic]{color_by}[/italic] ({scheme}, k={k}, {cmap})")

    if open_browser:
        webbrowser.open(out_path.resolve().as_uri())


if __name__ == "__main__":  # pragma: no cover
    main()
