"""Delineate candidate district-heating areas and aggregate heat and investment."""

import json
import sys
from io import BytesIO
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import rasterio
import shapely
from _plots import plot_district_heating_areas
from _schemas import DH_AREA_COLUMNS
from rasterio.features import geometry_mask, geometry_window, shapes
from scipy import ndimage


def identify_areas(
    density: np.ndarray,
    connected_heat: np.ndarray,
    country_mask: np.ndarray,
    selection: dict[str, Any],
) -> np.ndarray:
    """Join high-density cells across small gaps into candidate heating areas.

    Include edge and corner connections, then retain areas meeting the minimum
    total connected heat demand.
    """
    structure = np.ones((3, 3), dtype=bool)
    mask = country_mask & (density > selection["minimum_heat_per_hectare"])
    mask = ndimage.binary_closing(np.pad(mask, 1), structure=structure)[1:-1, 1:-1]
    mask &= country_mask
    labels, count = ndimage.label(mask, structure)
    totals = np.bincount(
        labels[mask], weights=connected_heat[mask], minlength=count + 1
    )
    selected = totals >= selection["minimum_heat_per_district_heating_area"]
    selected[0] = False
    return ndimage.label(selected[labels], structure)[0]


def calculate_country_areas(
    regions: gpd.GeoDataFrame,
    costs: rasterio.io.DatasetReader,
    heat: rasterio.io.DatasetReader,
    output: rasterio.io.DatasetWriter,
    *,
    country_id: str,
    connection_fraction: float,
    assessment_year: int,
    selection: dict[str, Any],
    cell_area_ha: float,
    offset: int,
) -> gpd.GeoDataFrame | None:
    """Delineate heating areas within a country and aggregate their potential and cost.

    Keep networks connected across the country's region boundaries and assign
    cells by their centres. Return one polygon or multipolygon per area with its
    size in hectares, demand and connected heat in MWh/year, and investment in EUR.
    Return None if no areas meet the heat thresholds.
    """
    window = geometry_window(costs, regions.geometry)
    transform = costs.window_transform(window)
    demand, connected = heat.read([1, 2], window=window, masked=True).filled(np.nan)
    country_mask = geometry_mask(
        regions.geometry, out_shape=demand.shape, transform=transform, invert=True
    )
    labels = identify_areas(demand / cell_area_ha, connected, country_mask, selection)
    selected = labels > 0
    count = int(labels.max())
    if not count:
        return None
    local_ids = labels[selected]

    def aggregate(values: np.ndarray) -> np.ndarray:
        """Sum cell values per area, excluding background and preserving unknown totals."""
        return np.bincount(local_ids, weights=values[selected], minlength=count + 1)[1:]

    ids = np.arange(offset + 1, offset + count + 1)
    connected_totals = aggregate(connected)
    investments = np.stack(
        [
            aggregate(costs.read(band, window=window, masked=True).filled(np.nan))
            for band in (1, 2, 3)
        ]
    )
    cells = np.bincount(local_ids, minlength=count + 1)[1:]
    # Corner-connected pieces belong to the same heating area.
    pieces = (
        gpd.GeoDataFrame(
            [
                {"local_id": int(value), "geometry": shapely.geometry.shape(geom)}
                for geom, value in shapes(labels, mask=selected, transform=transform)
            ],
            crs=costs.crs,
        )
        .dissolve(by="local_id")
        .sort_index()
    )
    areas = gpd.GeoDataFrame(
        {
            "area_id": ids,
            "country_id": country_id,
            "cell_count": cells,
            "area_ha": cells * cell_area_ha,
            "assessment_year": assessment_year,
            "connection_fraction": connection_fraction,
            "heat_demand_mwh_per_year": aggregate(demand),
            "heat_potential_mwh_per_year": connected_totals,
            "distribution_investment_eur": investments[0],
            "service_investment_eur": investments[1],
            "total_investment_eur": investments[2],
        },
        geometry=pieces.geometry.to_numpy(),
        crs=costs.crs,
    )
    # Preserve other countries' area IDs where country windows overlap.
    block = output.read(1, window=window)
    block[selected] = labels[selected] + offset
    output.write(block, 1, window=window)
    return areas


def calculate_areas(
    shapes_path: str, costs_path: str, heat_path: str, ids_path: str, areas_path: str
) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """Write candidate heating-area polygons, heat potentials, and investment totals.

    Select areas by heat density, connectivity, and minimum connected heat demand. 
    Treat each country as a continuous domain so
    processing boundaries cannot split networks at internal region borders.
    Write an area-ID raster and a GeoParquet with area in hectares, annual heat
    in MWh/year, and network investment in EUR.
    """
    area_frames = []
    offset = 0
    with rasterio.open(costs_path) as source, rasterio.open(heat_path) as heat:
        regions = gpd.read_parquet(shapes_path).to_crs(source.crs)
        tags = source.tags()
        p = json.loads(tags["assumptions"])
        selection = p["area_selection"]
        countries = json.loads(tags["country_parameters"])
        cell_area_ha = float(tags["cell_area_ha"])
        profile = source.profile.copy()
        profile.update(count=1, dtype="int32", nodata=0)
        with rasterio.open(ids_path, "w+", **profile) as output:
            output.set_band_description(1, "area_id")
            output.set_band_unit(1, "1")
            output.update_tags(
                **(tags | {"area_selection": json.dumps(selection, sort_keys=True)}),
                area_method="density, closing, connectivity and minimum connected annual heat",
            )
            for country_id, group in regions.groupby("country_id", sort=True):
                areas = calculate_country_areas(
                    group,
                    source,
                    heat,
                    output,
                    country_id=country_id,
                    connection_fraction=countries[country_id]["connection_fraction"],
                    assessment_year=int(tags["assessment_year"]),
                    selection=selection,
                    cell_area_ha=cell_area_ha,
                    offset=offset,
                )
                if areas is not None:
                    area_frames.append(areas)
                    offset += len(areas)
        areas = gpd.GeoDataFrame(
            pd.concat(area_frames, ignore_index=True)
            if area_frames
            else {
                name: pd.Series(dtype=dtype) for name, dtype in DH_AREA_COLUMNS.items()
            },
            geometry="geometry",
            crs=source.crs,
        )
        # Keep geometry metadata for GIS readers and assumptions for interpreting costs.
        with BytesIO() as buffer:
            areas.to_parquet(buffer, index=False)
            buffer.seek(0)
            table = pq.read_table(buffer)
            metadata = dict(table.schema.metadata)
            metadata[b"district_heating"] = json.dumps(tags, sort_keys=True).encode()
            pq.write_table(table.replace_schema_metadata(metadata), areas_path)
    return areas, regions


if __name__ == "__main__":
    sys.stderr = open(snakemake.log[0], "w", buffering=1)
    areas, regions = calculate_areas(
        snakemake.input.shapes,
        snakemake.input.costs,
        snakemake.input.heat,
        snakemake.output.ids,
        snakemake.output.areas,
    )
    plot_district_heating_areas(
        areas,
        regions,
        snakemake.output.plot,
        f"Candidate district-heating areas — {snakemake.wildcards.projection}, "
        f"{snakemake.wildcards.year}",
    )
