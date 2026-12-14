"""Estimate district-heating potential and network construction investment per cell."""

import json
import logging
import sys
from contextlib import ExitStack
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from _schemas import DistrictHeatingSharesSchema
from rasterio.features import geometry_mask
from rasterio.windows import Window, bounds, transform

logger = logging.getLogger(__name__)


def country_parameters(
    shares: pd.DataFrame,
    costs: pd.DataFrame,
    country: str,
    assessment_year: int,
    data_proxies: dict[str, list[str]],
) -> dict[str, Any]:
    """Return country parameters for district heating network sizing and costing.

    Use the assessment year to interpolate between the start and end years of the
    projection share table. Resolve internal costs independently using country proxies.
    """
    table = shares.set_index("country_id")
    cost_table = costs.set_index("country_id")
    weight = (assessment_year - table.start_year) / (table.end_year - table.start_year)
    weight = weight.clip(0, 1)
    table["connection_fraction"] = table.share_start + weight * (
        table.share_end - table.share_start
    )
    donors = data_proxies.get(country, [])
    result: dict[str, Any] = {"provenance": {}}
    for key in ("connection_fraction", "c1_eur_per_m", "c2_eur_per_m2"):
        source = table if key == "connection_fraction" else cost_table
        if country in source.index and pd.notna(source.at[country, key]):
            result[key] = float(source.at[country, key])
            selected = source.loc[[country]]
        else:
            values = source.reindex(donors)[key]
            result[key] = float(values.mean())
            selected = source.reindex(donors)
        result["provenance"][key] = selected[key].to_dict()
        if not np.isfinite(result[key]):
            raise ValueError(
                f"No finite district-heating {key} for {country} or its proxies."
            )
    return result


def distribution_trench_length(
    building_count: np.ndarray, share: float, p: dict[str, Any]
) -> np.ndarray:
    """Estimate distribution trench length in metres per cell.

    Apply distribution_length_curve to building_count * share, the expected
    connected buildings per cell. Return zero below the curve's minimum connected
    building count; this marks insufficient support for a network estimate.
    """
    curve = p["distribution_length_curve"]
    connected = building_count * share
    viable = connected >= curve["minimum_connected_buildings"]
    length = np.zeros_like(connected, dtype=float)
    length[viable] = (
        curve["log_slope_m"] * np.log(connected[viable]) + curve["intercept_m"]
    )
    return length


def service_trench_length(
    building_count: np.ndarray, share: float, cell_area_ha: float, p: dict[str, Any]
) -> np.ndarray:
    """Estimate service trench length in metres per cell.

    Convert building_count * share to connected buildings per hectare, apply
    service_length_curve, and scale by cell_area_ha. Cells without
    connected buildings receive zero length.
    """
    curve = p["service_length_curve"]
    connected = building_count * share
    length = np.zeros_like(connected, dtype=float)
    active = connected > 0
    with np.errstate(over="raise", divide="raise", invalid="raise"):
        density = connected[active] / cell_area_ha
        length[active] = (
            cell_area_ha
            * curve["asymptote_m_per_ha"]
            / (
                1
                + curve["logistic_a"]
                * np.exp(-curve["logistic_b_ha_per_building"] * density)
            )
        )
    return length


def service_pipe_diameter(
    density_mwh_per_m: np.ndarray,
    exponential_a_m: float,
    exponential_b_m_per_mwh: float,
    pipe_diameter_range_m: list[float],
) -> np.ndarray:
    """Estimate service-pipe diameter in metres using service_diameter_curve.

    density_mwh_per_m is annual connected heat per metre of service trench
    (MWh/m/year). Return NaN for negative or nonfinite density, or for diameters
    outside the configured physical range.
    """
    log_diameter = np.log(exponential_a_m) + exponential_b_m_per_mwh * density_mwh_per_m
    valid = (
        np.isfinite(log_diameter)
        & (density_mwh_per_m >= 0)
        & (log_diameter >= np.log(pipe_diameter_range_m[0]))
        & (log_diameter <= np.log(pipe_diameter_range_m[1]))
    )
    diameter = np.full_like(density_mwh_per_m, np.nan, dtype=float)
    diameter[valid] = np.exp(log_diameter[valid])
    return diameter


def network_costs(
    heat: np.ndarray,
    cell_area_ha: float,
    country: dict[str, Any],
    p: dict[str, Any],
    building_count: np.ndarray,
) -> np.ndarray:
    """Estimate distribution, service, and total network investment in EUR2020 per cell.

    For each network component, I = L * (C1 + C2 * d), where L is trench length
    in metres, d is pipe diameter in metres, C1 is the base construction cost in
    EUR/m, and C2 is the diameter-dependent coefficient in EUR/m². I is absolute
    investment per cell, without annualisation or division by cell area.

    """
    curve = p["distribution_diameter_curve"]
    share = country["connection_fraction"]
    distribution = distribution_trench_length(building_count, share, p)
    service = service_trench_length(building_count, share, cell_area_ha, p)
    result = np.full((3, heat.size), np.nan)
    if share == 0:
        return result
    active = (
        np.isfinite(heat)
        & (heat > 0)
        & np.isfinite(building_count)
        & (building_count > 0)
    )
    lengths = np.stack([distribution[active], service[active]])
    delivered_mwh = heat[active] * share
    density = np.divide(
        delivered_mwh, lengths, out=np.zeros_like(lengths), where=lengths > 0
    )
    diameter = np.full_like(density, curve["small_pipe_diameter_m"])
    large_distribution = (lengths[0] > 0) & (
        density[0] >= curve["small_pipe_density_mwh_per_m"]
    )
    diameter[0, large_distribution] = (
        curve["log_slope_m"] * np.log(density[0, large_distribution])
        + curve["intercept_m"]
    )
    diameter[1] = service_pipe_diameter(
        density[1],
        **p["service_diameter_curve"],
        pipe_diameter_range_m=p["pipe_diameter_range_m"],
    )
    valid = (
        np.isfinite(diameter)
        & (diameter >= p["pipe_diameter_range_m"][0])
        & (diameter <= p["pipe_diameter_range_m"][1])
        & (lengths > 0)
    )
    diameter[~valid] = np.nan
    investment = lengths * (
        country["c1_eur_per_m"] + country["c2_eur_per_m2"] * diameter
    )
    investment[investment == 0] = np.nan
    result[:2, active] = investment
    result[2, active] = investment.sum(axis=0)
    return result


def calculate_district_heating(
    shapes_path: str,
    demand_path: str,
    hot_water_path: str,
    country_parameters_path: str,
    shares_path: str,
    heat_output: str,
    costs_output: str,
    p: dict[str, Any],
    assessment_year: int,
    data_proxies: dict[str, Any],
    building_count_path: str,
) -> None:
    """Estimate per-cell connected heat and network investment for a projection year.

    Assign connection shares and cost coefficients by the country at each cell
    centre, retaining heat potential where network cost estimates are invalid.

    Investment covers network construction only, excluding generation, losses,
    pumping and O&M.
    """
    shapes = gpd.read_parquet(shapes_path)
    countries = sorted(shapes.country_id.unique())
    country_table = pd.read_csv(country_parameters_path)
    shares = DistrictHeatingSharesSchema.validate(pd.read_csv(shares_path))
    invalid_cells = 0
    invalid_heat = 0.0
    proxies = data_proxies["district_heating"]
    parameters = {
        c: country_parameters(shares, country_table, c, assessment_year, proxies)
        for c in countries
    }
    tags = {
        "assessment_year": assessment_year,
        "assumptions": json.dumps(p | {"data_proxies": proxies}, sort_keys=True),
        "country_parameters": json.dumps(parameters, sort_keys=True),
    }
    with ExitStack() as stack:
        heat = stack.enter_context(rasterio.open(demand_path))
        shapes = shapes.to_crs(heat.crs)
        hot_water = stack.enter_context(rasterio.open(hot_water_path))
        # Use the first demand/weather pair as the network assessment baseline.
        tags.update(heat.tags(1))
        buildings = stack.enter_context(rasterio.open(building_count_path))
        # Convert cell area from square metres to hectares; requires an equal-area CRS.
        cell_area_ha = abs(heat.transform.determinant) / 10000
        tags["cell_area_ha"] = cell_area_ha
        profile = dict(
            driver="GTiff",
            width=heat.width,
            height=heat.height,
            transform=heat.transform,
            crs=heat.crs,
            dtype="float64",
            nodata=np.nan,
            tiled=True,
            compress="deflate",
            BIGTIFF="IF_SAFER",
        )
        supply = stack.enter_context(
            rasterio.open(heat_output, "w", count=2, **profile)
        )
        costs = stack.enter_context(
            rasterio.open(costs_output, "w", count=3, **profile)
        )
        supply.descriptions = ("heat_demand", "connected_heat")
        supply.units = ("MWh/cell", "MWh/cell")
        costs.descriptions = (
            "distribution_investment",
            "service_investment",
            "total_investment",
        )
        costs.units = ("EUR/cell", "EUR/cell", "EUR/cell")
        for output in (supply, costs):
            output.update_tags(**tags)
        block_size = 512
        for row in range(0, heat.height, block_size):
            for col in range(0, heat.width, block_size):
                window = Window(
                    col,
                    row,
                    min(block_size, heat.width - col),
                    min(block_size, heat.height - row),
                )
                demand = sum(
                    source.read(1, window=window, masked=True)
                    .astype(float)
                    .filled(0 if source.nodata == 0 else np.nan)
                    for source in (heat, hot_water)
                )
                building_count = (
                    buildings.read(1, window=window, masked=True)
                    .astype(float)
                    .filled(np.nan)
                )
                candidates = shapes.iloc[
                    sorted(shapes.sindex.intersection(bounds(window, heat.transform)))
                ]
                supply_block = np.full((supply.count, *demand.shape), np.nan)
                cost_block = np.full((costs.count, *demand.shape), np.nan)
                for country, group in candidates.groupby("country_id", sort=True):
                    selected = geometry_mask(
                        group.geometry,
                        out_shape=demand.shape,
                        transform=transform(window, heat.transform),
                        invert=True,
                    )
                    share = parameters[country]["connection_fraction"]
                    supply_block[0, selected] = demand[selected]
                    supply_block[1, selected] = share * demand[selected]
                    cost_block[:, selected] = network_costs(
                        demand[selected],
                        cell_area_ha,
                        parameters[country],
                        p,
                        building_count[selected],
                    )
                invalid = (supply_block[1] > 0) & ~np.isfinite(cost_block[2])
                invalid_cells += int(invalid.sum())
                invalid_heat += float(supply_block[1, invalid].sum())
                supply.write(supply_block, window=window)
                costs.write(cost_block, window=window)
        for output in (supply, costs):
            output.update_tags(
                invalid_network_cells=invalid_cells,
                invalid_network_connected_heat_mwh_per_year=invalid_heat,
            )
        logger.info(
            "Undefined DH estimates: %s cells, %g connected MWh/year",
            invalid_cells,
            invalid_heat,
        )


if __name__ == "__main__":
    sys.stderr = open(snakemake.log[0], "w", buffering=1)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, force=True)
    calculate_district_heating(
        snakemake.input.shapes,
        snakemake.input.space_heat,
        snakemake.input.hot_water,
        snakemake.input.country_parameters,
        snakemake.input.shares,
        snakemake.output.heat,
        snakemake.output.costs,
        snakemake.params.assumptions,
        snakemake.params.assessment_year,
        snakemake.params.data_proxies,
        snakemake.input.building_count,
    )
