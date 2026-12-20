"""Calculate per-cell district-heating costs and identify coherent DH areas."""


rule district_heating:
    input:
        shapes=rules.prepare_shapes.output.shapes,
        space_heat="<space_heat_demand>",
        hot_water="<hot_water_demand>",
        building_count="<building_count>",
        country_parameters=workflow.source_path(
            "../internal/district_heating_country_parameters.csv"
        ),
        shares=lambda wc, path=workflow.pathvars.apply("<projections>"): path.replace(
            "{shares}", config["projections"][wc.projection]["district_heating_shares"]
        ),
    output:
        heat="<resources>/automatic/{shapes}/{projection}/district_heating/heat_mwh_per_year_{year}.tif",
        costs="<resources>/automatic/{shapes}/{projection}/district_heating/costs_eur_{year}.tif",
    log:
        "<logs>/{shapes}/{projection}/district_heating/district_heating_{year}.log",
    conda:
        "../envs/module.yaml"
    params:
        assumptions=config["district_heating"] | internal["district_heating"],
        assessment_year=lambda wc: int(wc.year),
        data_proxies=config["data_proxies"],
    message:
        "Calculate district-heating network costs [{wildcards}]."
    script:
        "../scripts/district_heating.py"


rule district_heating_areas:
    input:
        shapes=rules.prepare_shapes.output.shapes,
        costs=rules.district_heating.output.costs,
        heat=rules.district_heating.output.heat,
    output:
        ids="<resources>/automatic/{shapes}/{projection}/district_heating/area_ids_{year}.tif",
        areas="<district_heating_areas>",
        plot=report(
            "<resources>/automatic/shapes/{shapes}/{projection}/plots/district_heating_areas_{year}.png",
            category="European Building Heat",
            subcategory="District heating",
        ),
    log:
        "<logs>/{shapes}/{projection}/district_heating/district_heating_areas_{year}.log",
    conda:
        "../envs/module.yaml"
    message:
        "Identify coherent district-heating areas [{wildcards}]."
    script:
        "../scripts/district_heating_areas.py"
