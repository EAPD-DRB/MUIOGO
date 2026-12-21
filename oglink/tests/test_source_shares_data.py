"""The bundled McDuffie et al. (2021) source-share table is the published one.

The table says what share of each country's population-weighted PM2.5 comes from each emission
source (power, road transport, households, ...). The health channel's source-by-source response
rests on it, so these checks pin the file to its recorded provenance and catch any edit.

To re-check the table against the published spreadsheet, download Supplementary Data 1 (URL in
``oglink/data/mcduffie2021_provenance.json``) and run with ``OGLINK_MCDUFFIE_XLSX`` set to it.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
from pathlib import Path

import pytest

DATA = Path(__file__).resolve().parents[1] / "oglink" / "data"
PROVENANCE = json.loads((DATA / "mcduffie2021_provenance.json").read_text(encoding="utf-8"))
TABLE = DATA / PROVENANCE["file"]

SECTORS = [
    "agriculture_pct", "energy_coal_pct", "energy_noncoal_pct", "industry_coal_pct",
    "industry_noncoal_pct", "nonroad_transport_pct", "road_transport_pct", "residential_coal_pct",
    "residential_biofuel_pct", "residential_other_pct", "commercial_pct", "other_combustion_pct",
    "solvent_pct", "waste_pct", "intl_shipping_pct", "ag_waste_burning_pct",
    "other_open_fire_pct", "afcid_dust_pct", "windblown_dust_pct", "remaining_sources_pct",
]
HEADER = ["name", "pm25_exposure_ugm3", *SECTORS, "deaths_gbd2019crf", "deaths_gemm",
          "energy_total_pct"]


def _rows() -> list[dict[str, str]]:
    with TABLE.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _num(text: str) -> float | None:
    return None if text == "-" else float(text)


def test_table_matches_recorded_hash() -> None:
    assert hashlib.sha256(TABLE.read_bytes()).hexdigest() == PROVENANCE["sha256"]


def test_table_shape_and_columns() -> None:
    with TABLE.open(newline="", encoding="utf-8") as fh:
        header = next(csv.reader(fh))
    assert header == HEADER
    rows = _rows()
    assert len(rows) == PROVENANCE["rows"]
    assert len({r["name"] for r in rows}) == len(rows)


def test_sector_shares_add_to_100_and_energy_total_is_consistent() -> None:
    for row in _rows():
        shares = [_num(row[s]) for s in SECTORS]
        if all(v is None for v in shares):  # the source has no estimate for this area
            assert row["energy_total_pct"] == "-", row["name"]
            continue
        assert None not in shares, row["name"]
        assert 99.0 <= sum(shares) <= 101.0, row["name"]  # one-decimal rounding of 20 shares
        total = _num(row["energy_total_pct"])
        assert total == pytest.approx(_num(row["energy_coal_pct"]) + _num(row["energy_noncoal_pct"]))


def test_health_json_quotes_the_table() -> None:
    """The per-country energy shares in pm25_health.json are read from this table."""
    rows = {r["name"]: r for r in _rows()}
    health = json.loads((DATA / "pm25_health.json").read_text(encoding="utf-8"))
    checked = 0
    for country, entry in health["countries"].items():
        row = rows.get(country) or rows.get(country.replace(" ", "_"))
        assert row is not None, country
        assert entry["energy_coal_pct"] == _num(row["energy_coal_pct"]), country
        assert entry["energy_noncoal_pct"] == _num(row["energy_noncoal_pct"]), country
        assert entry["energy_share_pct"] == pytest.approx(_num(row["energy_total_pct"])), country
        checked += 1
    assert checked == len(health["countries"])


@pytest.mark.skipif(not os.environ.get("OGLINK_MCDUFFIE_XLSX"),
                    reason="set OGLINK_MCDUFFIE_XLSX to the downloaded Supplementary Data 1")
def test_table_matches_published_spreadsheet() -> None:
    openpyxl = pytest.importorskip("openpyxl")
    xlsx = Path(os.environ["OGLINK_MCDUFFIE_XLSX"])
    assert hashlib.sha256(xlsx.read_bytes()).hexdigest() == PROVENANCE["source"]["sha256"]
    sheet = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)[PROVENANCE["source"]["sheet"]]
    source = [r for r in list(sheet.iter_rows(values_only=True))[7:] if r and r[0]]
    ours = _rows()
    assert [str(r[0]) for r in source] == [r["name"] for r in ours]
    # ours: name, exposure, 20 sectors, GBD2019 deaths -> source columns 0..22; GEMM deaths -> 25
    pairs = list(zip(HEADER[:23], range(23))) + [("deaths_gemm", 25)]
    for src, row in zip(source, ours):
        for column, index in pairs[1:]:
            value = src[index]
            expected = None if value == "-" else float(value)
            assert _num(row[column]) == expected, (row["name"], column)
