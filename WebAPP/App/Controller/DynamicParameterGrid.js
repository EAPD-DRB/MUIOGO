import { Message } from "../../Classes/Message.Class.js";
import { Base } from "../../Classes/Base.Class.js";
import { Html, escapeHtml } from "../../Classes/Html.Class.js";
import { DataGrid } from "../../Classes/DataGrid.Class.js";
import { Osemosys } from "../../Classes/Osemosys.Class.js";
import { GROUPNAMES } from "../../Classes/Const.Class.js";
import { DEF } from "../../Classes/Definition.Class.js";
import { MessageSelect } from "./MessageSelect.js";

const ECHARTS_URL = 'References/echarts/echarts-6.1.0.min.js';

export class DynamicParameterGrid {
    static loadEcharts() {
        if (window.echarts) return Promise.resolve(window.echarts);
        if (this.echartsPromise) return this.echartsPromise;
        this.echartsPromise = new Promise((resolve, reject) => {
            const script = document.createElement('script');
            script.src = ECHARTS_URL;
            script.addEventListener('load', () => resolve(window.echarts), { once: true });
            script.addEventListener('error', () => { this.echartsPromise = null; reject(new Error('The chart library could not be loaded.')); }, { once: true });
            document.head.appendChild(script);
        });
        return this.echartsPromise;
    }

    static onLoad(owner, config, group, param) {
        Message.loaderStart('Loading data...');
        Base.getSession().then(response => {
            const casename = response.session;
            if (!casename) { Message.loaderEnd(); MessageSelect.init(name => this.refresh(owner, config, name)); return null; }
            return Promise.all([casename, Osemosys.getData(casename, 'genData.json'), Osemosys.getParamFile(), Osemosys.getData(casename, config.file)]);
        }).then(data => {
            if (!data) return;
            const [casename, genData, PARAMETERS, parameterData] = data;
            this.open(owner, config, new config.Model(casename, genData, parameterData, group, PARAMETERS, param));
        }).catch(error => { Message.loaderEnd(); Message.warning(error); });
    }

    static refresh(owner, config, casename) {
        Message.loaderStart('Loading data...');
        Base.setSession(casename).then(() => Promise.all([
            casename, Osemosys.getData(casename, 'genData.json'), Osemosys.getParamFile(), Osemosys.getData(casename, config.file)
        ])).then(data => {
            const [name, genData, PARAMETERS, parameterData] = data;
            this.open(owner, config, new config.Model(name, genData, parameterData, config.group, PARAMETERS, PARAMETERS[config.group][0].id));
        }).catch(error => { Message.loaderEnd(); Message.warning(error); });
    }

    static open(owner, config, model) {
        Message.clearMessages();
        Html.title(model.casename, model.PARAMNAMES[model.param], GROUPNAMES[model.group]);
        Html.ddlParams(model.PARAMETERS[model.group], model.param);
        if (owner.grid) owner.grid.destroy();
        const entities = model[config.entities];
        const ids = model[config.ids];
        const units = model[config.units];
        const columns = [
            { title: 'Scenario', field: 'Sc', frozen: true, minWidth: 100 },
            { title: 'Parameter', field: 'Param', frozen: true, minWidth: 130 },
            ...(config.showUnit ? [{ title: 'Unit', field: 'UnitId', frozen: true, minWidth: 75 }] : []),
            ...entities.map(entity => ({
                titleHtml: this.heading(entity[config.name], units[model.param][entity[config.id]]),
                field: entity[config.id], minWidth: 150,
                number: {
                    nullable: row => row.ScId !== 'SC_0',
                    validate: value => config.validate(model.param, value)
                }
            }))
        ];
        owner.grid = new DataGrid(config.grid, {
            rows: model.gridData[model.param], columns, key: row => row.ScId,
            layout: 'fitData', height: 'auto', decimals: model.d,
            rowClass: row => 'SC_' + model.scenarios.findIndex(sc => sc.ScenarioId === row.ScId),
            onChange: () => this.renderChart(owner, config, model),
            onInvalid: message => Message.smallBoxWarning('Validation', message, 3000)
        });
        if (model.scenariosCount > 1) {
            Html.lblScenario(model.scenariosCount); Html.ddlScenarios(model.scenarios, model.scenarios[1].ScenarioId);
        }
        this.applyFilter(owner, ids);
        this.loadEcharts().then(() => this.renderChart(owner, config, model)).catch(error => Message.warning(error));
        this.events(owner, config, model);
        Message.loaderEnd();
    }

    static heading(name, unit) {
        return `${escapeHtml(name)} <small style="color:darkgrey">[ ${escapeHtml(unit == null ? '' : unit)} ]</small>`;
    }

    static applyFilter(owner, ids, scenario = null) {
        owner.grid.setRowFilter(row => (scenario !== null && row.Sc === scenario) || ids.some(id => row[id] !== null && row[id] !== undefined));
    }

    static renderChart(owner, config, model) {
        if (!window.echarts) return;
        const element = document.querySelector(config.chart);
        if (!element) return;
        if (owner.chart && owner.chart.getDom() !== element) {
            owner.chart.dispose();
            owner.chart = null;
        }
        // Canvas makes getDataURL({type: 'png'}) a real, fully local PNG export.
        if (!owner.chart) owner.chart = window.echarts.init(element, null, { renderer: 'canvas' });
        const entities = model[config.entities], scenarios = model.scenarios;
        const rows = model.gridData[model.param];
        const type = owner.chartType || 'bar';
        owner.chart.setOption({
            animation: true,
            tooltip: { trigger: 'axis' },
            legend: {},
            grid: { left: 45, right: 20, top: 35, bottom: 60, containLabel: true },
            xAxis: { type: 'category', data: entities.map(item => config.scalar ? model.PARAMNAMES[model.param] : item[config.name]), axisLabel: { rotate: config.scalar ? 0 : 25 } },
            yAxis: { type: 'value', min: config.allowNegative(model.param) ? null : 0 },
            series: scenarios.map(sc => {
                const row = rows.find(item => item.ScId === sc.ScenarioId) || {};
                return {
                    name: sc.Scenario, type, stack: owner.stacked ? 'total' : undefined,
                    label: { show: owner.labels === true, position: type === 'line' ? 'top' : 'inside' },
                    data: entities.map(item => row[item[config.id]] == null ? 0 : row[item[config.id]])
                };
            })
        }, true);
    }

    static events(owner, config, model) {
        const ids = model[config.ids], entities = model[config.entities], units = model[config.units];
        $('#casePicker').off('click').on('click', '.selectCS', event => {
            event.preventDefault(); const name = $(event.currentTarget).attr('data-ps'); Html.updateCasePicker(name);
            this.refresh(owner, config, name); Message.smallBoxConfirmation('Confirmation!', 'Model ' + name + ' selected!', 3500);
        });
        $(config.save).off('click').on('click', event => {
            event.preventDefault(); const saveData = {};
            model.gridData[model.param].forEach(source => {
                const row = {}; ids.forEach(id => { row[id] = source[id]; });
                if (!saveData[source.ScId]) saveData[source.ScId] = []; saveData[source.ScId].push(row);
            });
            Osemosys.updateData(saveData, model.param, config.file).then(response => {
                Message.bigBoxSuccess('Model message', response.message, 3000);
                if (Base.AWS_SYNC == 1) Base.updateSync(model.casename, config.file);
            }).catch(error => Message.bigBoxDanger('Error message', error, null));
        });
        $('#osy-ryt').off('change').on('change', function () {
            model.param = this.value;
            model.d = config.decimals(model.param); owner.grid.setDecimals(model.d);
            owner.grid.setRows(model.gridData[model.param]);
            entities.forEach(entity => owner.grid.table.getColumn(entity[config.id]).updateDefinition({ title: DynamicParameterGrid.heading(entity[config.name], units[model.param][entity[config.id]]) }));
            Html.title(model.casename, model.PARAMNAMES[model.param], GROUPNAMES[model.group]);
            $('#decBtns').toggle(model.param !== 'OL'); $('#definition').html(`${DEF[model.group][model.param].definition}`);
            DynamicParameterGrid.applyFilter(owner, ids); DynamicParameterGrid.renderChart(owner, config, model);
        });
        $('#osy-openScData').off('click').on('click', event => { event.preventDefault(); const sc = $('#osy-scenarios').val(); Html.lblScenario(sc); this.applyFilter(owner, ids, sc); });
        $('#osy-hideScData').off('click').on('click', event => { event.preventDefault(); Html.lblScenario(model.scenariosCount); this.applyFilter(owner, ids); });
        $('#osy-removeScData').off('click').on('click', event => {
            event.preventDefault(); const sc = $('#osy-scenarios').val();
            model.gridData[model.param].filter(row => row.Sc === sc).forEach(row => ids.forEach(id => { row[id] = null; }));
            owner.grid.setRows(model.gridData[model.param]); Html.lblScenario(model.scenariosCount); this.applyFilter(owner, ids); this.renderChart(owner, config, model);
        });
        $('.switchChart').off('click').on('click', event => {
            event.preventDefault(); const requested = $(event.currentTarget).attr('data-chartType');
            owner.chartType = requested === 'line' ? 'line' : 'bar'; owner.stacked = requested === 'stackedcolumn'; this.renderChart(owner, config, model);
        });
        $('.toggleLabels').off('click').on('click', event => { event.preventDefault(); owner.labels = !owner.labels; this.renderChart(owner, config, model); });
        $('#exportPng').off('click').on('click', () => {
            if (!owner.chart) return; const link = document.createElement('a'); link.download = config.group + '.png';
            link.href = owner.chart.getDataURL({ type: 'png', pixelRatio: 2, backgroundColor: '#fff' }); link.click();
        });
        let compact = true;
        $('#resizeColumns').off('click').on('click', () => { owner.grid.fitColumns(compact ? ['Sc', 'Param'] : undefined); compact = !compact; });
        $('#xlsAll').off('click').on('click', event => {
            event.preventDefault(); const names = model[config.names];
            const data = owner.grid.visibleRows().map(source => {
                const row = { Sc: source.Sc, Param: source.Param }; ids.forEach(id => { row[names[id]] = source[id]; }); return row;
            });
            Base.prepareCSV(model.casename, data).then(response => { Message.smallBoxInfo('Model message', response.message, 3000); $('#csvDownload').trigger('click'); window.location = $('#csvDownload').attr('href'); }).catch(error => Message.bigBoxDanger('Error message', error, null));
        });
        $('#decUp').off('click').on('click', event => { event.preventDefault(); model.d = DataGrid.clampDecimals(model.d + 1); owner.grid.setDecimals(model.d); });
        $('#decDown').off('click').on('click', event => { event.preventDefault(); model.d = DataGrid.clampDecimals(model.d - 1); owner.grid.setDecimals(model.d); });
        $('#showLog').off('click').on('click', event => { event.preventDefault(); $('#definition').html(`${DEF[model.group][model.param].definition}`).toggle('slow'); });
    }
}
