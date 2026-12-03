# European Building Heat

This module prepares time series of heat demand and heat supply technologies for buildings in European countries.

<p align="center">
  <img src="./figures/yearly_heat_demand_profile.png" width="80%">
  <br>
  <em>Example 2023 daily heat-demand profile (seven-day rolling mean).</em>
</p>


## About
<!-- Please do not modify this templated section -->

This is a modular `snakemake` workflow created as part of the [Modelblocks project](https://www.modelblocks.org/). It can be imported directly into any `snakemake` workflow.

For more information, please consult the Modelblocks [documentation](https://modelblocks.readthedocs.io/en/latest/),
the [integration example](./tests/integration/Snakefile),
and the `snakemake` [documentation](https://snakemake.readthedocs.io/en/stable/snakefiles/modularization.html).

## Overview

This module combines national annual heat-demand statistics with weather-driven
hourly profiles and scales them to user-provided European regions using
building floor area, population, and heating degree days (HDD).

It additionally gives hourly electricity demand from heat pumps based on weather profiles, and identifies district heating areas and the heat that can theoretically be supplied through these.

Named projections scale future energy demand.

Data processing steps:

<p align="center">
  <img src="./figures/rulegraph.png" width="100%" alt="Snakemake rule graph of the current workflow">
</p>

1. Validate the user-provided regions, retaining land shapes and their input IDs.
2. Download published building grids or generate them from EUBUCCO/Microsoft
   buildings, census floor area, and GHSL population, according to
   [`building_rasters.source`](config/README.md#building-rasters).
3. Combine Eurostat, JRC-IDEES, ECUK, and Swiss statistics into national useful
   heat demand. Calculate heating degree days (HDD) from ERA5 temperatures.
4. Allocate space heat using sector building support times HDD^elasticity,
   hot water using building support, and cooking using population.

<p align="center">
  <img src="./figures/annual_heat_demand.png" width="50%">
</p>

5. Derive building-type shares and timezones, then combine ERA5 weather with
   When2Heat profiles for space heat and hot water.
6. Aggregate profiles to shapes, align local behaviour to UTC, and scale each
   profile to its annual demand total.
7. Calculate air-source and ground-source heat-pump COP and electricity demand.
8. Export annual demand tables and rasters, hourly demand and normalized sink
   profiles, building counts, and diagnostic figures for Snakemake reports.
9. Calculate district heating cost and potential and identify possible district heating networks.

### District heating

The `district_heating_areas` GeoParquet contains candidate network polygons,
annual connected space-heat and hot-water potential (MWh/year), and distribution,
service, and total network investment (EUR2020). Areas are selected by heat density,
connectivity, and minimum connected heat demand; economic viability is not assessed.
Investment covers network construction only, excluding generation, losses,
pumping, and O&M. Costs retain the [source coefficient prices](workflow/internal/README.md),
without discounting, annualisation, or inflation adjustment.

<p align="center">
  <img src="./figures/district_heating_areas.png" width="80%" alt="Candidate district-heating polygons in the Randstad, coloured by connected annual heat density">
  <br>
  <em>Example candidate areas in the Randstad, Netherlands.
</p>

### Timezone handling

Timezone assignment uses each shape's centroid in the configured projected CRS,
or an interior point if the centroid falls outside the shape. The point is
transformed to EPSG:4326 and intersected with the land-only timezone boundaries.
It must match exactly one valid IANA timezone. Assignment failures identify the
affected shapes and point coordinates.

When2Heat hourly factors are interpreted in local civil time and selected onto
a canonical UTC hourly index. The spring daylight-saving gap is skipped and
the repeated autumn hour is selected twice. ERA5 analysis timestamps remain UTC.

## Configuration

Please consult the configuration [README](./config/README.md) and
[example](./config/config.yaml) for all configuration options.

Earth Data Hub access requires an account and an API key. Look at
[their webpage](https://earthdatahub.destine.eu) for how to obtain one.
Save the key by itself in the `edh_api` input file defined in
[INTERFACE.yaml](./INTERFACE.yaml).

## Input / output structure

Please consult the [interface file](./INTERFACE.yaml) for more information.

## Development
<!-- Please do not modify this templated section -->

We use [`pixi`](https://pixi.sh/) as our package manager for development.
Once installed, run the following to clone this repository and install all dependencies.

```shell
git clone git@github.com:modelblocks-org/module_euro_building_heat.git
cd module_euro_building_heat
pixi install --all
```

Please be aware that this is a multi-environment project (see [pixi.toml](./pixi.toml) for details).
- `default`: includes the module dependencies plus development and test tools.
Because it contains `Snakemake`, `conda` and `pytest` as dependencies it **should not be used** in `Snakemake` rules.
- `module`: contains minimal dependencies used in `Snakemake` rules.
If modified, be sure to export it to `Snakemake` so it can be recreated by module users:

```shell
# create module.yaml and conda-spec pin files in workflow/envs/
pixi run export-snakemake-env module
```


## Testing
<!-- Please do not modify this templated section -->

To run the integration tests:

```shell
pixi run test-integration
```

To test a minimal example of a workflow using this module:

```shell
pixi shell
cd tests/integration/
snakemake --use-conda --cores 2
```

To run a more comprehensive test and generate a Snakemake report with figures, use the following command:

```shell
pixi run pytest tests/local_test.py -k test_full_run
```

This runs the scopes configured in [tests/local_test.py](tests/local_test.py).

## References

This module is based on the following research and datasets:

- EUBUCCO v0.2 building footprints: <https://docs.eubucco.com/v0.2/>
- Microsoft Global ML Building Footprints: <https://github.com/microsoft/GlobalMLBuildingFootprints>
- Floor-area/compactness methodology: Müller et al. (2019), <https://doi.org/10.3390/en12244789>
- When2Heat heat-demand profile methodology and parameters:
  <https://github.com/oruhnau/when2heat>
- Earth Data Hub ERA5 hourly single-level weather data used for temperature,
  wind speed, soil temperature, and grid definitions:
  <https://earthdatahub.destine.eu/collections/era5/datasets/era5-single-levels-atmosphere>
- When2Heat demand profile parameter archive:
  <https://zenodo.org/records/10965295>
- JRC-IDEES 2023 energy demand data:
  <https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/JRC-IDEES/JRC-IDEES-2023_v1>
- GHSL GHS-POP R2023A gridded population data:
  <https://human-settlement.emergency.copernicus.eu/ghs_pop2023.php>
- Timezone Boundary Builder, whose land-only boundary data is derived from OpenStreetMap and distributed under the Open
  Data Commons Open Database License (ODbL):
  <https://github.com/evansiroky/timezone-boundary-builder/>
- Eurostat household end-use and energy-balance datasets, distributed here via
  the Euro-Calliope dataset mirror:
  <https://github.com/calliope-project/euro-calliope-datasets>
- Swiss Federal Office of Energy statistics for Swiss energy balances and
  end-use demand:
  <https://www.bfe.admin.ch/bfe/en/home/versorgung/statistik-und-geodaten/energiestatistiken.html>

## Contributors ✨

Thanks goes to these wonderful people, sorted alphabetically ([emoji key](https://allcontributors.org/en/reference/emoji-key/)):

<!-- ALL-CONTRIBUTORS-LIST:START - Do not remove or modify this section -->
<!-- prettier-ignore-start -->
<!-- markdownlint-disable -->
<table>
  <tbody>
    <tr>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/brynpickering"><img src="https://avatars.githubusercontent.com/u/17178478?v=4?s=100" width="100px;" alt="Bryn Pickering"/><br /><sub><b>Bryn Pickering</b></sub></a><br /><a href="#ideas-brynpickering" title="Ideas, Planning, & Feedback">🤔</a> <a href="https://github.com/modelblocks-org/module_euro_building_heat/commits?author=brynpickering" title="Code">💻</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://orcid.org/0000-0003-2288-6423"><img src="https://avatars.githubusercontent.com/u/72193617?v=4?s=100" width="100px;" alt="Ivan Ruiz Manuel"/><br /><sub><b>Ivan Ruiz Manuel</b></sub></a><br /><a href="https://github.com/modelblocks-org/module_euro_building_heat/commits?author=irm-codebase" title="Code">💻</a> <a href="#ideas-irm-codebase" title="Ideas, Planning, & Feedback">🤔</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/jnnr"><img src="https://avatars.githubusercontent.com/u/32454596?v=4?s=100" width="100px;" alt="Jann Launer"/><br /><sub><b>Jann Launer</b></sub></a><br /><a href="https://github.com/modelblocks-org/module_euro_building_heat/commits?author=jnnr" title="Code">💻</a></td>
      <td align="center" valign="top" width="14.28%"><a href="http://www.pfenninger.org"><img src="https://avatars.githubusercontent.com/u/141709?v=4?s=100" width="100px;" alt="Stefan Pfenninger-Lee"/><br /><sub><b>Stefan Pfenninger-Lee</b></sub></a><br /><a href="https://github.com/modelblocks-org/module_euro_building_heat/commits?author=sjpfenninger" title="Code">💻</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/Yegberink"><img src="https://avatars.githubusercontent.com/u/152057926?v=4?s=100" width="100px;" alt="Yegberink"/><br /><sub><b>Yegberink</b></sub></a><br /><a href="#ideas-Yegberink" title="Ideas, Planning, & Feedback">🤔</a> <a href="https://github.com/modelblocks-org/module_euro_building_heat/commits?author=Yegberink" title="Code">💻</a> <a href="#maintenance-Yegberink" title="Maintenance">🚧</a> <a href="https://github.com/modelblocks-org/module_euro_building_heat/commits?author=Yegberink" title="Documentation">📖</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/mbrmbrmbrmbr"><img src="https://avatars.githubusercontent.com/u/175977791?v=4?s=100" width="100px;" alt="Machteld van den Broek"/><br /><sub><b>Machteld van den Broek</b></sub></a><br /><a href="#projectManagement-mbrmbrmbrmbr" title="Project Management">📆</a> <a href="#mentoring-mbrmbrmbrmbr" title="Mentoring">🧑‍🏫</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/tud-mchen6"><img src="https://avatars.githubusercontent.com/u/133768452?v=4?s=100" width="100px;" alt="mchen6"/><br /><sub><b>mchen6</b></sub></a><br /><a href="https://github.com/modelblocks-org/module_euro_building_heat/commits?author=tud-mchen6" title="Code">💻</a></td>
    </tr>
  </tbody>
</table>

<!-- markdownlint-restore -->
<!-- prettier-ignore-end -->

<!-- ALL-CONTRIBUTORS-LIST:END -->

This project follows the [all-contributors](https://github.com/all-contributors/all-contributors) specification. Contributions of any kind welcome!
