# Health-channel data and provenance

The health channel needs two separate country inputs:

- GBD 2023 ambient-PM2.5-attributable deaths and disability by age: the baseline burden and age profiles.
- Where the country's outdoor PM2.5 comes from, by source (McDuffie et al. 2021, below), and the
  deaths-to-PM2.5 elasticity at the country's exposure (`oglink/data/pm25_health.json`).

The channel weights each source's CLEWS emissions change by that source's share of the air, turns the
result into a change in deaths and illness, and passes it to OG as a mortality shock and an
effective-labour change; it does not constrain CLEWS activity. Method:
[the design note](https://github.com/marcelolafleur/ogclews-link/blob/main/docs/design/emissions-to-health-dose-response.md)
in ogclews-link.

## Bundled country coverage

All bundled files describe 2023, Both sexes, All Population, and the risk **Ambient particulate matter
pollution** (`rei_id=86`). They contain Deaths and YLDs, with Number, Rate and Percent metrics.

| Country | CSV under `IHME-GBD_2023_DATA/` | Records | Multiplier |
| --- | --- | ---: | --- |
| Philippines | `IHME-GBD_2023_DATA-a2dc02fe-1.csv` | 1,118 | Present |
| Indonesia | `IHME-GBD_2023_DATA-IDN.csv` | 1,118 | Present |
| South Africa | `IHME-GBD_2023_DATA-ZAF.csv` | 1,118 | Present |
| Ethiopia | `IHME-GBD_2023_DATA-ETH.csv` | 1,118 | Present |
| Brazil | Deferred by user | — | Not yet calibrated |

Brazil is explicitly deferred at the user's request for this change. Its estimates exist in GBD 2023,
but a matching age-specific export has not yet been obtained. The official detailed-data endpoints
require an IHME sign-in. Aggregate or age-standardised published
Brazil totals cannot supply the missing age profiles or YLD inputs. No replacement country or
synthetic burden is used. A country without a matching default CSV takes the existing health-channel
skip path; this is not a validated estimate of zero health effects.

## Source of the recovered country extracts

Indonesia, South Africa and Ethiopia were recovered from the original linker's multi-country export:

- Repository: <https://github.com/marcelolafleur/ogclews-link>
- Revision: `4134763e00234cd499cd744b36e400888f228278`
- File: `IHME-GBD_2023_DATA/IHME-GBD_2023_DATA-a20a92ea-1.csv`
- Immutable source: <https://raw.githubusercontent.com/marcelolafleur/ogclews-link/4134763e00234cd499cd744b36e400888f228278/IHME-GBD_2023_DATA/IHME-GBD_2023_DATA-a20a92ea-1.csv>
- Source SHA-256: `81ce2033f8fa3f5479354d12d882651754d562f5f7c8294dff76eee113da7ab1`

Each new CSV retains the original header and original records byte-for-byte, selecting its country and
Deaths/YLDs measures. Numeric text and uncertainty bounds are not reformatted or rounded. The
Philippines CSV is unchanged: all its 1,118 records have identical values and uncertainty bounds in the
recovered export. File hashes and record counts are in `IHME-GBD_2023_DATA/sources.json`. The source
export's original citation is preserved in `citation.txt`.

## Refreshing or adding a country

Download from the [IHME GBD Results tool](https://vizhub.healthdata.org/gbd-results/), retaining the
citation and recording the export's provenance and hashes. Use these selections for a comparable file:

- GBD round and year: **GBD 2023 / 2023**.
- Context: **Risk**; risk: **Ambient particulate matter pollution** (`rei_id=86`).
- Population group: **All Population**; sex: **Both**.
- Location: the exact country's name, including **Brazil** for the outstanding extract.
- Measures: **Deaths** and **YLDs (Years Lived with Disability)**.
- Metrics: **Number** and **Rate**; Percent may also be retained.
- Causes: **All causes**, **Ischemic heart disease**, **Stroke**, **Chronic obstructive pulmonary
  disease**, and **Diabetes mellitus type 2**.
- Ages: `<1 year`, `12-23 months`, `2-4 years`, then five-year bins `5-9` through `90-94`, and `95+`.
  `All ages` may also be retained for totals. Do not substitute age-standardised rates for age-specific
  rates or sum overlapping summary age groups.

`CountryConfig.gbd_year` selects the observation year. Automatic file discovery requires a matching
country, year, population group, sex, risk and All-causes Deaths/Rate record. The readers subsequently
validate the mortality age support and morbidity inputs. Explicit `gbd_burden_csv` settings, including
`None`, override discovery. A new country also needs its own deaths-to-PM2.5 elasticity
(`pm25_crf_elasticity`, one of the linker's settings below); without one, the health channel stops
and says so.

## Source shares of ambient PM2.5 (McDuffie et al. 2021)

`oglink/data/mcduffie2021_pm25_source_shares.csv` gives, for 2017, the share of population-weighted
ambient PM2.5 that comes from each of 20 emission sources (power, industry, road and non-road transport,
household fuels, agriculture, dust and others) for world regions, 204 countries and some sub-national
areas. It is taken from Supplementary Data 1 of McDuffie et al. (2021), *Nature Communications* 12,
3594, [doi:10.1038/s41467-021-23853-y](https://doi.org/10.1038/s41467-021-23853-y), published under
CC BY 4.0.

`oglink/data/mcduffie2021_provenance.json` records the download link, the fingerprints (SHA-256) of
both the published spreadsheet and our table, and what was changed. In short, every kept value is the
published one. We dropped confidence bounds and disease-specific columns and added one summed column,
`energy_total_pct`. On 2026-12-09 all 425 rows were compared cell by cell with the published sheet and
found identical. Areas with no estimate in the source (for example Suva) show `-` throughout.

To re-check, download the spreadsheet from the link in the provenance file and run
`tests/test_source_shares_data.py` with `OGLINK_MCDUFFIE_XLSX` set to its path.

## Changing the linker's settings, including the source shares

The linker's adjustable settings work the way OG-Core's parameters do. Every setting, with a plain
description, its allowed range and its default, is in `oglink/data/oglink_default_parameters.json`.
You change a setting by writing only that setting, in one of two places; the later one wins:

1. **For a country:** a `"parameters": {...}` block in the country's entry of the countries file.
2. **For one run:** a file `oglinkParams.json` in the CLEWS run folder (the folder passed as
   `--clews-run`, where MUIOGO keeps each run), found automatically, just as MUIOGO keeps `ogcParams.json`
   for OG runs. Outside MUIOGO, `oglink run --params <file>` names the file instead.

For example, an `oglinkParams.json` that raises power's share of the air to 15% and phases the health
effects in over 8 years:

```json
{"pm25_source_shares": {"energy": 15}, "health_phase_in_periods": 8}
```

Keys starting with `_` are comments. Before any model solves, the run checks every setting: an unknown
name (with a "did you mean"), a wrong type or a value outside its range stops the run with a plain
message. The run prints which settings each layer changed, and the run record (`oglink_manifest.json`,
`link_parameters`) stores every final value and the layer that set it.

**The source shares** (`pm25_source_shares`) start from the McDuffie row for the country, or for the
area named by `pm25_shares_area`, such as `"Manila"` for a city-level CLEWS case. Each layer *changes*
the shares below it:

- The sectors it names are set exactly.
- The other sectors keep their proportions to each other and are scaled so the total stays the same. The
  shares already add up to about 100%, so raising one means the rest must shrink. The run prints the
  scale factor (0.942 for raising the Philippines' energy share from 9.8% to 15%).
- A group name sets several McDuffie sectors at once, in their existing ratio: `energy` (coal + non-coal),
  `industry`, `residential` (coal, biofuel, other), `transport` (road + non-road) and `dust`.
- A value can be a path through time, `{"energy": {"2020": 10, "2040": 20}}`: linear between the years
  given, flat outside them.
- A name that is not a sector or group of the shares below is refused, which catches typos.

The shares can also come as a CSV file with columns `sector,share_pct` (optionally `year`). A relative
path is read from the folder of the file that names it. Two cases **replace** the shares instead of
changing them:

- a single number, such as `31.6`: the share of PM2.5 from all the sources CLEWS models, taken together;
- `"pm25_source_shares_replace": true` in the same layer, for a complete study with its own sector list.

Shares are percentages between -100 and 100; small negative shares are legitimate and appear in
McDuffie's table. They must add up to at most 100. What no listed sector accounts for is treated as
unchanged by the policy.

## Checks

From the repository root, with MUIOGO's Python and declared dependencies:

```sh
PYTHONPATH=oglink .venv/bin/python -m pytest -c oglink/pytest.ini oglink/tests
```

`test_health_data.py` checks all bundled country/year/risk identities, full-precision file hashes,
unique record keys, finite values and uncertainty bounds, disjoint mortality age-bin totals, mortality
and morbidity profiles, and the complete result-reading path from synthetic CLEWS emissions to real
country mortality and labour inputs. These checks do not launch an optimizer.

`test_source_shares_data.py` pins the McDuffie table to its recorded fingerprint, checks that each
area's source shares add up to 100, and checks that `pm25_health.json` quotes the table correctly.
`test_parameters.py` and `test_pm25_shares.py` check the settings layers, how shares are changed or
replaced, and the checks on user settings.
