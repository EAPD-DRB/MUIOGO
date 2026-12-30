"""Economy cases that use the country's own model with several industries."""
import json
import sys
import types

import pytest

from Classes.OGCore import OGReport, OGSchema
from Classes.OGCore.CalibrationRegistry import CalibrationRegistry
from Classes.OGCore.OGCoreCase import OGCoreCase
from Classes.OGCore.RunJob import RunJob

BASE = {
    "M": {"title": "Number of industries", "type": "int", "value": [{"value": 1}]},
    "I": {"title": "Number of goods", "type": "int", "value": [{"value": 1}]},
    "gamma": {"title": "Capital share", "type": "float", "value": [{"value": [0.3]}]},
}
SEVERAL = {"M": 3, "I": 2, "gamma": [0.2, 0.3, 0.6]}


@pytest.fixture
def country(tmp_path):
    """An installed country, with the file for several industries unless it is taken away."""
    package = tmp_path / "OG-XYZ" / "ogxyz"
    package.mkdir(parents=True)
    ogcore = tmp_path / "OG-XYZ" / "ogcore"
    ogcore.mkdir()
    (ogcore / "default_parameters.json").write_text(json.dumps(BASE))
    (package / "ogxyz_default_parameters.json").write_text(json.dumps({"gamma": [0.4]}))
    (package / "ogxyz_multi_industry_parameters.json").write_text(json.dumps(SEVERAL))
    python = tmp_path / "python"
    python.write_text("")
    CalibrationRegistry.upsert({
        "country_id": "XYZ", "package_name": "ogxyz", "install_state": "installed",
        "local_path": str(tmp_path / "OG-XYZ"), "python_path": str(python), "commit_sha": "abc"})
    return package


def _save(client, several, name="c1"):
    data = {"ogc-casename": name, "country_id": "XYZ"}
    if several is not None:
        data["ogc-several-industries"] = several
    return client.post("/ogc/saveCase", json={"data": data})


def test_the_list_of_countries_says_who_has_several_industries(client, country):
    def listed():
        return client.get("/ogc/getInstalledCalibrations").get_json()["calibrations"][0]
    assert listed()["several_industries"] == {"industries": 3, "goods": 2}
    (country / "ogxyz_multi_industry_parameters.json").rename(country / "other.json")
    assert listed()["several_industries"] is None


def test_a_case_keeps_the_choice_it_was_made_with(client, country):
    assert _save(client, True).get_json()["status_code"] == "created"
    assert OGCoreCase("XYZ", "c1").several_industries
    assert client.get("/ogc/getCases").get_json()[0]["several_industries"] is True
    # an edit cannot change it, in either direction
    assert _save(client, None).get_json()["status_code"] == "edited"
    assert OGCoreCase("XYZ", "c1").several_industries
    _save(client, None, "c2")
    _save(client, True, "c2")
    assert not OGCoreCase("XYZ", "c2").several_industries


def test_a_country_without_the_file_refuses_the_choice(client, country):
    (country / "ogxyz_multi_industry_parameters.json").rename(country / "other.json")
    answer = _save(client, True)
    assert answer.status_code == 400 and "no model with several industries" in answer.get_json()["message"]
    assert not OGCoreCase("XYZ", "c1").case_path.exists()


def test_the_parameter_page_shows_the_values_the_run_will_use(client, country):
    _save(client, True)
    _save(client, None, "one")
    several, _ = OGSchema.build_schema(OGCoreCase("XYZ", "c1"))
    one, _ = OGSchema.build_schema(OGCoreCase("XYZ", "one"))
    assert (several["M"]["default"], several["gamma"]["default"]) == (3, [0.2, 0.3, 0.6])
    assert several["gamma"]["title"] == "Capital share"
    assert (one["M"]["default"], one["gamma"]["default"]) == (1, [0.4])
    assert OGSchema.get_parameter_default(OGCoreCase("XYZ", "c1"), "gamma") == ([0.2, 0.3, 0.6], None)
    assert OGSchema.get_parameter_default(OGCoreCase("XYZ", "one"), "gamma") == ([0.4], None)


def test_the_run_is_told_and_older_results_stay_valid(client, country):
    _save(client, True)
    _save(client, None, "one")
    several, one = OGCoreCase("XYZ", "c1"), OGCoreCase("XYZ", "one")
    assert RunJob._resolve_country_env(several)[0]["several_industries"] is True
    assert "several_industries" not in RunJob._resolve_country_env(one)[0]
    assert several._calibration_identity()["several_industries"] is True
    assert "several_industries" not in one._calibration_identity()


def test_results_by_industry_are_told_by_name_not_by_length():
    meta = {"S": 80, "J": 3, "industry_labels": ["Farming", "Power", "Other"], "good_labels": ["Food", "Power"]}
    sample = {"Y_m": [1, 2, 3], "p_i": [1, 2], "other": [1, 2, 3], "Y": 5}
    dims = {k: v["dims"] for k, v in OGReport.catalog(list(sample), sample, meta).items()}
    assert dims == {"Y_m": "industry", "p_i": "good", "other": "group", "Y": "scalar"}
    # results made before the names were kept
    assert OGReport.dims_of([1, 2, 3], {"S": 80, "J": 3}, "Y_m") == "vector"


# ── the worker, with a stand-in for OG-Core ──────────────────────────────────
@pytest.fixture
def worker(monkeypatch, country):
    np = pytest.importorskip("numpy")
    ogcore = types.ModuleType("ogcore")
    ogcore.__version__ = "0"
    monkeypatch.setitem(sys.modules, "ogcore", ogcore)
    from Classes.OGCore import ogc_worker

    package = types.ModuleType("ogxyz")
    package.__file__ = str(country / "__init__.py")

    class Calibration:
        def __init__(self, p, update_from_api=False):
            assert update_from_api is False
            self.seen = dict(p.values)

        def get_dict(self):
            return {"gamma": [0.9], "alpha_c": [1.0]}

    package.Calibration = Calibration
    constants = types.ModuleType("ogxyz.constants")
    constants.PROD_DICT = {"Farming": [], "Power": [], "Other": []}
    monkeypatch.setitem(sys.modules, "ogxyz", package)
    monkeypatch.setitem(sys.modules, "ogxyz.constants", constants)
    yield ogc_worker, np
    monkeypatch.delitem(sys.modules, "Classes.OGCore.ogc_worker", raising=False)


class _Parameters:
    def __init__(self):
        self.values = {}

    def update_specifications(self, revision):
        self.values.update(revision)


def test_the_countrys_file_goes_last_over_its_defaults_and_calibration(worker):
    ogc_worker, _ = worker
    status = types.SimpleNamespace(provenance={})
    several, one = _Parameters(), _Parameters()
    ogc_worker._apply_country_layers(several, {"package_name": "ogxyz", "several_industries": True}, status)
    ogc_worker._apply_country_layers(one, {"package_name": "ogxyz"}, status)
    assert several.values == {"M": 3, "I": 2, "gamma": [0.2, 0.3, 0.6], "alpha_c": [1.0]}
    assert one.values == {"gamma": [0.9], "alpha_c": [1.0]}


def test_the_worker_takes_the_names_from_the_country(worker):
    ogc_worker, _ = worker
    country = {"package_name": "ogxyz"}
    assert ogc_worker._names(country, "PROD_DICT", 3, "Industry") == ["Farming", "Power", "Other"]
    assert ogc_worker._names(country, "PROD_DICT", 2, "Industry") == ["Industry 1", "Industry 2"]
    assert ogc_worker._names(country, "CONS_DICT", 2, "Good") == ["Good 1", "Good 2"]
    assert ogc_worker._names(None, "PROD_DICT", 1, "Industry") == ["Industry 1"]
