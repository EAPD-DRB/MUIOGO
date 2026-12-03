"""Behavioral coverage for the dependency-free scenario-order list."""

from pathlib import Path
from urllib.parse import urlsplit

import pytest

pytest.importorskip("pytest_playwright")
from playwright.sync_api import expect

WEBAPP = Path(__file__).resolve().parents[2] / "WebAPP"


@pytest.fixture
def scenario_page(page):
    html = """<!doctype html><html><body>
    <div id="osy-sc0"></div><div id="osy-scOrder"></div>
    <script src="/References/jquery/jquery-3.4.1.min.js"></script>
    <script type="module">
    import {Html} from '/Classes/Html.Class.js';
    import {SortableList} from '/Classes/SortableList.Class.js';
    window.SortableList = SortableList;
    Html.renderScOrder([
        {ScenarioId:'SC_0', Scenario:'Default', Desc:'Default', Active:true},
        {ScenarioId:'SC_1', Scenario:'Reference', Desc:'Reference', Active:true},
        {ScenarioId:'SC_2', Scenario:'Policy', Desc:'Policy', Active:false},
        {ScenarioId:'SC_3', Scenario:'High demand', Desc:'High demand', Active:true}
    ]);
    window.scenarioReady = true;
    </script></body></html>"""

    def respond(route):
        path = urlsplit(route.request.url).path
        if path == "/":
            route.fulfill(body=html, content_type="text/html")
            return
        asset = WEBAPP / path.lstrip("/")
        if asset.is_file():
            route.fulfill(path=str(asset))
        else:
            route.abort()

    page.route("http://scenario.test/**", respond)
    page.goto("http://scenario.test/")
    page.wait_for_function("window.scenarioReady")
    return page


def test_scenario_order_preserves_default_and_active_flags(scenario_page):
    page = scenario_page
    expect(page.locator("#osy-sc0 > .sortable-item")).to_have_count(1)
    expect(page.locator("#osy-sc0 input")).to_be_checked()
    expect(page.locator("#osy-sc0 input")).to_be_disabled()
    assert page.evaluate("SortableList.ids('#osy-scOrder')") == ["SC_1", "SC_2", "SC_3"]
    expect(page.locator("#osy-scOrder input#SC_1")).to_be_checked()
    expect(page.locator("#osy-scOrder input#SC_2")).not_to_be_checked()
    expect(page.locator("#osy-scOrder input#SC_3")).to_be_checked()


def test_scenario_order_drag_changes_only_the_list_order(scenario_page):
    page = scenario_page
    page.locator("#osy-scOrder > #SC_3").drag_to(page.locator("#osy-scOrder > #SC_1"))
    assert page.evaluate("SortableList.ids('#osy-scOrder')") == ["SC_3", "SC_1", "SC_2"]
    expect(page.locator("#osy-scOrder input#SC_1")).to_be_checked()
    expect(page.locator("#osy-scOrder input#SC_2")).not_to_be_checked()
    expect(page.locator("#osy-scOrder input#SC_3")).to_be_checked()
