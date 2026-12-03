# Internal data

[`district_heating_country_parameters.csv`](district_heating_country_parameters.csv)
contains country-specific construction-cost coefficients for district-heating
networks, keyed by ISO alpha-3 country code. Cost per metre is
`c1_eur_per_m + c2_eur_per_m2 × pipe_diameter_m`.
The coefficients come from Table A-1 of
[Fallahnejad’s thesis](https://repositum.tuwien.at/handle/20.500.12708/203902).
The table labels them in EUR without an explicit price year. Section 4.5.3
reports the study's investment results in EUR2020. This is used as the base year for the monetary values. 
Countries without coefficients use the configured `data_proxies.district_heating`
donors; raster metadata records the contributing country values.
