"""Behavioral coverage for migrating Config away from jQWidgets."""

import copy
import json
import shutil
import threading
from pathlib import Path

import pytest

pytest.importorskip("pytest_playwright")
from playwright.sync_api import expect
from werkzeug.serving import make_server

from app import app as flask_app
from Classes.Base import Config

REPO_ROOT = Path(__file__).resolve().parents[2]
SOURCE_STORAGE = REPO_ROOT / "WebAPP" / "DataStorage"
FILES = ("Parameters.json", "Variables.json", "Duals.json", "Indicators.json")


@pytest.fixture(scope="module")
def config_storage(tmp_path_factory):
    root = tmp_path_factory.mktemp("ConfigStorage")
    for name in FILES:
        shutil.copy2(SOURCE_STORAGE / name, root / name)
    # The shipped catalogue currently has no indicators. Add one only to this
    # temporary copy so the existing formula editor and its replacement are testable.
    indicators = {
        "R": [{
            "id": "TEST_IND", "value": "Test Indicator", "name": "TestIndicator",
            "setrelation": ["r"], "formulaRule": {"cat": [{"var": "OV"}]},
            "unitRule": {"cat": [{"var": "number"}]},
        }]
    }
    (root / "Indicators.json").write_text(json.dumps(indicators, indent=4), encoding="utf-8")
    return root


@pytest.fixture(scope="module")
def config_url(config_storage):
    patch = pytest.MonkeyPatch()
    patch.setattr(Config, "DATA_STORAGE", config_storage)
    patch.setitem(flask_app.config, "SECRET_KEY", flask_app.config.get("SECRET_KEY") or "test-secret-key")
    server = make_server("127.0.0.1", 0, flask_app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    thread.join(timeout=10)
    patch.undo()


def read_catalogues(storage):
    return {name: json.loads((storage / name).read_text(encoding="utf-8")) for name in FILES}


def first_difference(actual, expected, path="root"):
    if type(actual) is not type(expected):
        return f"{path}: {actual!r} ({type(actual).__name__}) != {expected!r} ({type(expected).__name__})"
    if isinstance(actual, dict):
        if actual.keys() != expected.keys():
            return f"{path}: keys {list(actual)} != {list(expected)}"
        for key in actual:
            difference = first_difference(actual[key], expected[key], f"{path}.{key}")
            if difference:
                return difference
    elif isinstance(actual, list):
        if len(actual) != len(expected):
            return f"{path}: lengths {len(actual)} != {len(expected)}"
        for index, (left, right) in enumerate(zip(actual, expected)):
            difference = first_difference(left, right, f"{path}[{index}]")
            if difference:
                return difference
    elif actual != expected:
        return f"{path}: {actual!r} != {expected!r}"
    return None


def open_config(page, config_url):
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(f"{config_url}/#/Config")
    expect(page.locator("#osy-gridParam[role='grid'], #osy-gridParam.tabulator")).to_be_visible()


def test_all_config_tabs_render_their_catalogues(page, config_url):
    open_config(page, config_url)
    for tab, grid in (
        ("Params", "osy-gridParam"),
        ("Vars", "osy-gridVar"),
        ("Duals", "osy-gridDual"),
        ("Indicators", "osy-gridIndicator"),
    ):
        page.click(f"#{tab}")
        expect(page.locator(f"#{grid}")).to_be_visible()
        count = page.evaluate(
            """selector => {
                const tables = window.Tabulator && Tabulator.findTable(selector);
                if (tables && tables.length) return tables[0].getData().length;
                return $(selector).jqxGrid('getrows').length;
            }""",
            f"#{grid}",
        )
        assert count > 0


def test_default_edit_saves_without_changing_other_catalogue_data(page, config_url, config_storage):
    before = read_catalogues(config_storage)
    expected = copy.deepcopy(before)
    target_group = next(group for group, rows in expected["Parameters.json"].items() if rows)
    target = expected["Parameters.json"][target_group][0]
    new_value = float(target["default"]) + 0.125
    target["default"] = new_value

    open_config(page, config_url)
    page.evaluate(
        """([group, id, value]) => {
            const selector = '#osy-gridParam';
            const tables = window.Tabulator && Tabulator.findTable(selector);
            if (tables && tables.length) {
                tables[0].getRow(group + '|' + id).getCell('default').setValue(value);
                return;
            }
            const rows = $(selector).jqxGrid('getrows');
            const index = rows.findIndex(row => row.groupId === group && row.id === id);
            $(selector).jqxGrid('setcellvalue', index, 'default', value);
        }""",
        [target_group, target["id"], new_value],
    )
    with page.expect_response(lambda response: response.url.endswith("/saveParamFile") and response.status == 200):
        page.click("#osy-saveData")

    actual = read_catalogues(config_storage)
    assert actual == expected, first_difference(actual, expected)


def test_unit_and_indicator_rule_editors_open_for_the_selected_row(page, config_url, config_storage):
    open_config(page, config_url)
    page.locator("#osy-gridParam .updateRule").first.click()
    expect(page.locator("#osy-unitRule")).to_be_visible()
    expect(page.locator("#unitTitle")).not_to_be_empty()
    expect(page.locator("#osy-unitRuleSort1, #osy-unitRuleSort2")).to_have_count(2)
    source = page.locator("#osy-unitRuleSort1 > .sortable-item").first
    moved_id = source.get_attribute("id")
    before_count = page.locator("#osy-unitRuleSort2 > .sortable-item").count()
    source.drag_to(page.locator("#osy-unitRuleSort2"))
    expect(page.locator("#osy-unitRuleSort2 > .sortable-item")).to_have_count(before_count + 1)
    page.click("#btnSaveRule")
    with page.expect_response(lambda response: response.url.endswith("/saveParamFile") and response.status == 200):
        page.click("#osy-saveData")
    parameters = read_catalogues(config_storage)["Parameters.json"]
    first_group = next(group for group, rows in parameters.items() if rows)
    assert {part["var"] for part in parameters[first_group][0]["unitRule"]["cat"]} >= {moved_id}

    page.click("#Indicators")
    page.locator("#osy-gridIndicator .updateRule").first.click()
    expect(page.locator("#osy-unitRule")).to_be_visible()
    expect(page.locator("#unitTitle")).not_to_be_empty()
