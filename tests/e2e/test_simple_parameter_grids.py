"""Focused browser coverage for the simple shared parameter-grid migrations."""

import json
import os
import shutil
import threading
from pathlib import Path
from urllib.parse import unquote, urlparse

import pytest

pytest.importorskip("pytest_playwright")
from playwright.sync_api import expect
from werkzeug.serving import make_server

from app import app as flask_app
from Classes.Base import Config

REPO_ROOT = Path(__file__).resolve().parents[2]
SOURCE_STORAGE = Path(os.environ.get("MUIOGO_TEST_DATA_STORAGE", REPO_ROOT / "WebAPP" / "DataStorage"))
CASE = "CLEWs Demo"

SPECS = [
    {
        "group": "RY", "param": "RY_TEST", "file": "RY.json",
        "grid": "osy-gridRY", "save": "osy-saveRYTdata",
        "keys": {}, "value": 3.125,
    },
    {
        "group": "RYTE", "param": "EAR", "file": "RYTE.json",
        "grid": "osy-gridRYTE", "save": "osy-saveRYTEdata",
        "keys": {"TechId": None, "EmisId": None}, "value": 0.625,
    },
    {
        "group": "RYTSM", "param": "TFS", "file": "RYTSM.json",
        "grid": "osy-gridRYTSM", "save": "osy-saveRYTSMdata",
        "keys": {"TechId": None, "StgId": None, "MoId": None}, "value": 0.875,
    },
    {
        "group": "RYCn", "param": "UCC", "file": "RYCn.json",
        "grid": "osy-gridRYCn", "save": "osy-saveRYCndata",
        "keys": {"ConId": None}, "value": 12.25,
    },
    {
        "group": "RYTs", "param": "YS", "file": "RYTs.json",
        "grid": "osy-gridRYTs", "save": "osy-saveRYTsdata",
        "keys": {"TsId": None}, "value": 0.375,
    },
    {
        "group": "RYCTs", "param": "SDP", "file": "RYCTs.json",
        "grid": "osy-gridRYCTs", "save": "osy-saveRYCTsdata",
        "keys": {"CommId": None, "TsId": None}, "value": 0.125,
    },
    {
        "group": "RYSeDt", "param": "DIDT", "file": "RYSeDt.json",
        "grid": "osy-gridRYSeDt", "save": "osy-saveRYSeDtdata",
        "keys": {"SeId": None, "DtId": None}, "value": 0.875,
    },
    {
        "group": "RYTTs", "param": "CF", "file": "RYTTs.json",
        "grid": "osy-gridRYTTs", "save": "osy-saveRYTTsdata",
        "keys": {"TechId": None, "TsId": None}, "value": 0.75,
    },
    {
        "group": "RYTM", "param": "TAIML", "file": "RYTM.json",
        "grid": "osy-gridRYTM", "save": "osy-saveRYTMdata",
        "keys": {"TechId": None, "MoId": None}, "value": 4.25,
    },
    {
        "group": "RYTM", "param": "VC", "file": "RYTM.json",
        "grid": "osy-gridRYTM", "save": "osy-saveRYTMdata",
        "keys": {"TechId": None, "MoId": None}, "value": -0.125,
    },
    {
        "group": "RYTCM", "param": "OAR", "file": "RYTCM.json",
        "grid": "osy-gridRYTCM", "save": "osy-saveRYTCMdata",
        "keys": {"TechId": None, "CommId": None, "MoId": None}, "value": 0.625,
    },
    {
        "group": "RYTEM", "param": "EACR", "file": "RYTEM.json",
        "grid": "osy-gridRYTEM", "save": "osy-saveRYTEMdata",
        "keys": {"TechId": None, "EmisId": None, "MoId": None}, "value": -0.25,
    },
    {
        "group": "RTSM", "param": "TFS", "file": "RTSM.json",
        "grid": "osy-gridRTSM", "save": "osy-saveRTSMdata",
        "keys": {"TechId": None, "StgId": None, "MoId": None},
        "field": "Value", "value": 0.5,
    },
    {
        "group": "RYTC", "param": "ITCR", "file": "RYTC.json",
        "grid": "osy-gridRYTC", "save": "osy-saveRYTCdata",
        "keys": {"TechId": None, "CommId": None}, "value": 0.015,
    },
    {
        "group": "RYTCn", "param": "CAM", "file": "RYTCn.json",
        "grid": "osy-gridRYTCn", "save": "osy-saveRYTCndata",
        "keys": {"TechId": None, "ConId": None}, "value": -0.5,
    },
]


@pytest.fixture(scope="module")
def storage(tmp_path_factory):
    root = tmp_path_factory.mktemp("DataStorage")
    for item in SOURCE_STORAGE.iterdir():
        if item.is_file():
            shutil.copy2(item, root / item.name)
    shutil.copytree(SOURCE_STORAGE / CASE, root / CASE)
    parameters_path = root / "Parameters.json"
    parameters = json.loads(parameters_path.read_text(encoding="utf-8"))
    parameters["RY"] = [{
        "id": "RY_TEST", "value": "Region Year Compatibility", "name": "RegionYearCompatibility",
        "default": 0, "enable": True, "menu": 1, "setrelation": ["r", "y"],
        "unitRule": {"cat": [""]},
    }]
    parameters["RYTE"] = [{
        "id": "EAR", "value": "Emission Activity Ratio", "name": "EmissionActivityRatio",
        "default": 0, "enable": True, "menu": 1, "setrelation": ["r", "y", "t", "e"],
        "unitRule": {"cat": [""]},
    }]
    parameters["RYTSM"] = parameters["RTSM"]
    parameters_path.write_text(json.dumps(parameters, indent=4), encoding="utf-8")
    gen_data = json.loads((root / CASE / "genData.json").read_text(encoding="utf-8"))
    scenarios = gen_data["osy-scenarios"]
    years = gen_data["osy-years"]
    ry_data = {
        "RY_TEST": {
            scenario["ScenarioId"]: [{str(year): 1 if index == 0 else None for year in years}]
            for index, scenario in enumerate(scenarios)
        }
    }
    (root / CASE / "RY.json").write_text(json.dumps(ry_data, indent=4), encoding="utf-8")
    emission_rows = [
        (tech["TechId"], emission_id)
        for tech in gen_data["osy-tech"]
        for emission_id in tech["EAR"]
    ]
    ryte_data = {
        "EAR": {
            scenario["ScenarioId"]: [
                {
                    "TechId": tech_id, "EmisId": emission_id,
                    **{str(year): 1 if scenario_index == 0 else None for year in years},
                }
                for tech_id, emission_id in emission_rows
            ]
            for scenario_index, scenario in enumerate(scenarios)
        }
    }
    (root / CASE / "RYTE.json").write_text(json.dumps(ryte_data, indent=4), encoding="utf-8")
    mode_ids = range(1, int(gen_data["osy-mo"]) + 1)
    rytsm_data = {
        param: {
            scenario["ScenarioId"]: [
                {
                    "TechId": storage[param], "StgId": storage["StgId"], "MoId": mode_id,
                    **{str(year): 1 if scenario_index == 0 else None for year in years},
                }
                for storage in gen_data["osy-stg"] if storage[param]
                for mode_id in mode_ids
            ]
            for scenario_index, scenario in enumerate(scenarios)
        }
        for param in ("TFS", "TTS")
    }
    (root / CASE / "RYTSM.json").write_text(json.dumps(rytsm_data, indent=4), encoding="utf-8")
    for spec in SPECS:
        if not spec["keys"]:
            continue
        data = json.loads((root / CASE / spec["file"]).read_text(encoding="utf-8"))
        row = next(
            row for row in data[spec["param"]]["SC_0"]
            if all(key in row and row[key] is not None for key in spec["keys"])
        )
        spec["keys"] = {key: row[key] for key in spec["keys"]}
    pwrcoa = next(tech["TechId"] for tech in gen_data["osy-tech"] if tech["Tech"] == "PWRCOA")
    next(spec for spec in DYNAMIC_SPECS if spec["group"] == "RT")["field"] = pwrcoa
    return root


@pytest.fixture(scope="module")
def parameter_url(storage):
    patch = pytest.MonkeyPatch()
    patch.setattr(Config, "DATA_STORAGE", storage)
    patch.setitem(flask_app.config, "SECRET_KEY", flask_app.config.get("SECRET_KEY") or "test-secret-key")
    server = make_server("127.0.0.1", 0, flask_app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    thread.join(timeout=10)
    patch.undo()


def serve_storage(route, storage):
    relative = unquote(urlparse(route.request.url).path).split("/DataStorage/", 1)[1]
    path = (storage / relative).resolve()
    if storage.resolve() in path.parents and path.is_file():
        route.fulfill(path=path)
    else:
        route.fulfill(status=404)


def saved_value(storage, spec):
    data = json.loads((storage / CASE / spec["file"]).read_text(encoding="utf-8"))
    row = next(
        row for row in data[spec["param"]]["SC_0"]
        if all(row[key] == value for key, value in spec["keys"].items())
    )
    return row[spec.get("field", "2020")]


@pytest.mark.parametrize("spec", SPECS, ids=lambda spec: spec["group"])
def test_edit_save_and_reload(page, parameter_url, storage, spec):
    page.route("**/DataStorage/**", lambda route: serve_storage(route, storage))
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(parameter_url)
    page.evaluate(
        """async (casename) => {
            localStorage.setItem('osy-model', 'clews');
            await fetch('/setSession', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                        body: JSON.stringify({case: casename})});
        }""",
        CASE,
    )
    page.goto(f"{parameter_url}/#/{spec['group']}/{spec['param']}")

    selector = f"#{spec['grid']}"
    expect(page.locator(f"{selector}.tabulator .tabulator-row").first).to_be_visible()
    table = f"Tabulator.findTable('{selector}')[0]"
    key = "|".join(str(part) for part in ["SC_0", *spec["keys"].values()])
    field = spec.get("field", "2020")
    page.evaluate(
        f"([key, field, value]) => {table}.getRow(key).getCell(field).setValue(value)",
        [key, field, spec["value"]],
    )

    with page.expect_response(lambda response: response.url.endswith("/updateData") and response.status == 200):
        page.click(f"#{spec['save']}")
    assert saved_value(storage, spec) == spec["value"]

    page.reload()
    expect(page.locator(f"{selector}.tabulator .tabulator-row").first).to_be_visible()
    assert page.evaluate(f"([key, field]) => {table}.getRow(key).getData()[field]", [key, field]) == spec["value"]

    if spec["group"] == "RY":
        expect(page.locator("#osy-chartRY canvas")).to_be_visible()
        chart = page.evaluate(
            """() => echarts.getInstanceByDom(document.querySelector('#osy-chartRY')).getOption()"""
        )
        assert chart["xAxis"][0]["data"][0] == "2020"
        base_series = next(series for series in chart["series"] if series["name"] == "SC_0")
        assert base_series["data"][0] == spec["value"]

    if spec["group"] == "RYTE":
        expect(page.locator("#osy-chartRYTE canvas")).to_be_visible()
        chart = page.evaluate(
            """() => echarts.getInstanceByDom(document.querySelector('#osy-chartRYTE')).getOption()"""
        )
        assert page.locator("#osy-techs").input_value() == spec["keys"]["TechId"]
        assert page.locator("#osy-emis").input_value() == spec["keys"]["EmisId"]
        base_series = next(series for series in chart["series"] if series["name"] == "SC_0")
        assert base_series["data"][0] == spec["value"]
        page.locator("#osy-techs").select_option("TEC_bh0wr")
        expect(page.locator("#osy-emis")).to_have_value("EMI_0")
        page.locator("#osy-emis").select_option("EMI_6ku9o")
        assert page.evaluate(
            """() => echarts.getInstanceByDom(document.querySelector('#osy-chartRYTE'))
                .getOption().series.some(series => series.name === 'SC_0')"""
        )


def test_ry_empty_scenario_override_remains_null(page, parameter_url, storage):
    gen_data = json.loads((storage / CASE / "genData.json").read_text(encoding="utf-8"))
    scenario_id = gen_data["osy-scenarios"][1]["ScenarioId"]
    page.route("**/DataStorage/**", lambda route: serve_storage(route, storage))
    page.goto(parameter_url)
    page.evaluate(
        """async (casename) => {
            localStorage.setItem('osy-model', 'clews');
            await fetch('/setSession', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                        body: JSON.stringify({case: casename})});
        }""",
        CASE,
    )
    page.goto(f"{parameter_url}/#/RY/RY_TEST")
    expect(page.locator("#osy-gridRY.tabulator .tabulator-row").first).to_be_visible()
    page.evaluate(
        """scenario => Tabulator.findTable('#osy-gridRY')[0].getRow(scenario).getCell('2020').setValue(null)""",
        scenario_id,
    )
    with page.expect_response(lambda response: response.url.endswith("/updateData") and response.status == 200):
        page.click("#osy-saveRYTdata")

    data = json.loads((storage / CASE / "RY.json").read_text(encoding="utf-8"))
    assert data["RY_TEST"][scenario_id][0]["2020"] is None


def test_ryte_empty_scenario_override_remains_null(page, parameter_url, storage):
    gen_data = json.loads((storage / CASE / "genData.json").read_text(encoding="utf-8"))
    scenario_id = gen_data["osy-scenarios"][1]["ScenarioId"]
    page.route("**/DataStorage/**", lambda route: serve_storage(route, storage))
    page.goto(parameter_url)
    page.evaluate(
        """async (casename) => {
            localStorage.setItem('osy-model', 'clews');
            await fetch('/setSession', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                        body: JSON.stringify({case: casename})});
        }""",
        CASE,
    )
    page.goto(f"{parameter_url}/#/RYTE/EAR")
    expect(page.locator("#osy-gridRYTE.tabulator .tabulator-row").first).to_be_visible()
    page.evaluate(
        """scenario => Tabulator.findTable('#osy-gridRYTE')[0]
            .getRow(`${scenario}|TEC_0|EMI_0`).getCell('2020').setValue(null)""",
        scenario_id,
    )
    with page.expect_response(lambda response: response.url.endswith("/updateData") and response.status == 200):
        page.click("#osy-saveRYTEdata")

    data = json.loads((storage / CASE / "RYTE.json").read_text(encoding="utf-8"))
    row = next(item for item in data["EAR"][scenario_id] if item["TechId"] == "TEC_0" and item["EmisId"] == "EMI_0")
    assert row["2020"] is None


def test_ryte_scenario_filter_and_remove_target_the_selected_pair(page, parameter_url, storage):
    gen_data = json.loads((storage / CASE / "genData.json").read_text(encoding="utf-8"))
    scenario = gen_data["osy-scenarios"][1]
    row_key = f"{scenario['ScenarioId']}|TEC_0|EMI_0"
    page.route("**/DataStorage/**", lambda route: serve_storage(route, storage))
    page.goto(parameter_url)
    page.evaluate(
        """async (casename) => {
            localStorage.setItem('osy-model', 'clews');
            await fetch('/setSession', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                        body: JSON.stringify({case: casename})});
        }""",
        CASE,
    )
    page.goto(f"{parameter_url}/#/RYTE/EAR")
    expect(page.locator("#osy-gridRYTE.tabulator .tabulator-row").first).to_be_visible()
    page.evaluate(
        """([key, value]) => Tabulator.findTable('#osy-gridRYTE')[0]
            .getRow(key).getCell('2020').setValue(value)""",
        [row_key, 4.5],
    )
    page.locator("#osy-scenarios").select_option(label=scenario["Scenario"])
    page.locator("#osy-techNames").select_option(label="MINCOA")
    page.locator("#osy-emiNames").select_option(label="CO2")
    page.click("#osy-openScData")
    assert row_key in page.evaluate(
        """() => Tabulator.findTable('#osy-gridRYTE')[0].getRows('active').map(row => row.getIndex())"""
    )
    page.click("#osy-removeScData")
    assert page.evaluate(
        """key => Tabulator.findTable('#osy-gridRYTE')[0].getRow(key).getData()['2020']""", row_key
    ) is None


def test_rytsm_empty_activity_keeps_the_model_selection_workflow(page, parameter_url, storage):
    path = storage / CASE / "RYTSM.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["TFS"]["SC_0"] = []
    path.write_text(json.dumps(data, indent=4), encoding="utf-8")

    page.route("**/DataStorage/**", lambda route: serve_storage(route, storage))
    page.goto(parameter_url)
    page.evaluate(
        """async (casename) => {
            localStorage.setItem('osy-model', 'clews');
            await fetch('/setSession', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                        body: JSON.stringify({case: casename})});
        }""",
        CASE,
    )
    page.goto(f"{parameter_url}/#/RYTSM/TFS")
    expect(page.get_by_text("There is no activity defined!")).to_be_visible()
    expect(page.get_by_text("Please select model to proceed.")).to_be_visible()


def test_rtsm_empty_activity_keeps_the_model_selection_workflow(page, parameter_url, storage):
    path = storage / CASE / "RTSM.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["TTS"]["SC_0"] = []
    path.write_text(json.dumps(data, indent=4), encoding="utf-8")

    page.route("**/DataStorage/**", lambda route: serve_storage(route, storage))
    page.goto(parameter_url)
    page.evaluate(
        """async (casename) => {
            localStorage.setItem('osy-model', 'clews');
            await fetch('/setSession', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                        body: JSON.stringify({case: casename})});
        }""",
        CASE,
    )
    page.goto(f"{parameter_url}/#/RTSM/TTS")
    expect(page.get_by_text("Selected model has no activity defines.")).to_be_visible()
    expect(page.get_by_text("Please select model to proceed.")).to_be_visible()


DYNAMIC_SPECS = [
    {
        "group": "R", "param": "DR", "file": "R.json", "grid": "osy-gridR",
        "save": "osy-saveRYTdata", "field": "value", "value": 0.075,
    },
    {
        "group": "RT", "param": "OL", "file": "RT.json", "grid": "osy-gridRT",
        "save": "osy-saveRYTdata", "field": None, "value": 7,
    },
    {
        # RE's legacy columns deliberately had no active non-negative validator.
        "group": "RE", "param": "MPEL", "file": "RE.json", "grid": "osy-gridRE",
        "save": "osy-saveRYTdata", "field": "EMI_0", "value": -12.5,
    },
    {
        "group": "RS", "param": "OLS", "file": "RS.json", "grid": "osy-gridRS",
        "save": "osy-saveRSdata", "field": "STG_8sgc3", "value": 9,
    },
]


def saved_dynamic_value(storage, spec):
    data = json.loads((storage / CASE / spec["file"]).read_text(encoding="utf-8"))
    return data[spec["param"]]["SC_0"][0][spec["field"]]


@pytest.mark.parametrize("spec", DYNAMIC_SPECS, ids=lambda spec: spec["group"])
def test_dynamic_grid_edit_chart_save_and_reload(page, parameter_url, storage, spec):
    page.route("**/DataStorage/**", lambda route: serve_storage(route, storage))
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(parameter_url)
    page.evaluate(
        """async (casename) => {
            localStorage.setItem('osy-model', 'clews');
            await fetch('/setSession', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                        body: JSON.stringify({case: casename})});
        }""",
        CASE,
    )
    page.goto(f"{parameter_url}/#/{spec['group']}/{spec['param']}")

    selector = f"#{spec['grid']}"
    expect(page.locator(f"{selector}.tabulator .tabulator-row").first).to_be_visible()
    expect(page.locator(f"#osy-chart{spec['group']} canvas")).to_be_visible()
    table = f"Tabulator.findTable('{selector}')[0]"
    page.evaluate(
        f"([field, value]) => {table}.getRow('SC_0').getCell(field).setValue(value)",
        [spec["field"], spec["value"]],
    )

    with page.expect_response(lambda response: response.url.endswith("/updateData") and response.status == 200):
        page.click(f"#{spec['save']}")
    assert saved_dynamic_value(storage, spec) == spec["value"]

    page.reload()
    expect(page.locator(f"{selector}.tabulator .tabulator-row").first).to_be_visible()
    assert page.evaluate(
        f"field => {table}.getRow('SC_0').getData()[field]", spec["field"]
    ) == spec["value"]

