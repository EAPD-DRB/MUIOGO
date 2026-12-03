import { Message } from "../../Classes/Message.Class.js";
import { Base } from "../../Classes/Base.Class.js";
import { Html } from "../../Classes/Html.Class.js";
import { DataGrid } from "../../Classes/DataGrid.Class.js";
import { Osemosys } from "../../Classes/Osemosys.Class.js";
import { GROUPNAMES } from "../../Classes/Const.Class.js";
import { DEF } from "../../Classes/Definition.Class.js";
import { MessageSelect } from "./MessageSelect.js";

const ECHARTS_URL = 'References/echarts/echarts-6.1.0.min.js';

export class SharedParameterGrid {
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
            if (!this.ensureRows(owner, config, casename, parameterData, param)) return;
            const model = new config.Model(casename, genData, parameterData, group, PARAMETERS, param);
            this.initPage(owner, config, model);
            this.initEvents(owner, config, model);
        }).catch(error => { Message.loaderEnd(); Message.warning(error); });
    }

    static refresh(owner, config, casename) {
        Message.loaderStart('Loading data...');
        Base.setSession(casename).then(() => Promise.all([
            casename, Osemosys.getData(casename, 'genData.json'), Osemosys.getParamFile(), Osemosys.getData(casename, config.file)
        ])).then(data => {
            const [name, genData, PARAMETERS, parameterData] = data;
            const param = PARAMETERS[config.group][0].id;
            if (!this.ensureRows(owner, config, name, parameterData, param)) return;
            const model = new config.Model(name, genData, parameterData, config.group, PARAMETERS, param);
            this.initPage(owner, config, model);
            this.initEvents(owner, config, model);
        }).catch(error => { Message.loaderEnd(); Message.warning(error); });
    }

    static ensureRows(owner, config, casename, parameterData, param) {
        if (!config.requireRows || (parameterData[param] && parameterData[param].SC_0 && parameterData[param].SC_0.length)) return true;
        Message.loaderEnd();
        MessageSelect.activity(name => this.refresh(owner, config, name), casename);
        Message.warning('There is no activity defined!');
        return false;
    }

    static initPage(owner, config, model) {
        Message.clearMessages();
        Html.title(model.casename, model.PARAMNAMES[model.param], GROUPNAMES[model.group]);
        Html.ddlParams(model.PARAMETERS[model.group], model.param);
        if (owner.grid) owner.grid.destroy();
        owner.grid = new DataGrid(config.grid, {
            rows: model.gridData[model.param], columns: model.columns,
            key: row => [row.ScId, ...config.keys.map(key => row[key])].join('|'),
            layout: 'fitColumns', decimals: model.d, rowClass: model.rowClass,
            onChange: () => this.renderChart(owner, config, model),
            onInvalid: message => Message.smallBoxWarning('Validation', message, 3000)
        });
        if (model.scenariosCount > 1) {
            Html.lblScenario(model.scenariosCount);
            Html.ddlScenarios(model.scenarios, model.scenarios[1].ScenarioId);
            this.applyFilter(owner, model);
        }
        if (config.chart) this.loadEcharts().then(() => this.renderChart(owner, config, model)).catch(error => Message.warning(error));
    }

    static renderChart(owner, config, model) {
        if (!config.chart || !window.echarts) return;
        const element = document.querySelector(config.chart);
        if (!element) return;
        if (owner.chart && owner.chart.getDom() !== element) { owner.chart.dispose(); owner.chart = null; }
        if (!owner.chart) owner.chart = window.echarts.init(element, null, { renderer: 'canvas' });
        const rows = model.gridData[model.param];
        const type = owner.chartType || 'bar';
        owner.chart.setOption({
            animation: true,
            tooltip: { trigger: 'axis' },
            legend: {},
            grid: { left: 45, right: 20, top: 35, bottom: 50, containLabel: true },
            xAxis: { type: 'category', data: model.years },
            yAxis: { type: 'value', min: 0 },
            series: model.scenarios.map(scenario => {
                const row = rows.find(item => item.ScId === scenario.ScenarioId) || {};
                return {
                    name: scenario.Scenario, type, stack: owner.stacked ? 'total' : undefined,
                    label: { show: owner.labels === true, position: type === 'line' ? 'top' : 'inside' },
                    data: model.years.map(year => row[year] == null ? 0 : row[year])
                };
            })
        }, true);
    }

    static applyFilter(owner, model, sc = null) {
        owner.grid.setRowFilter(row => (sc !== null && row.Sc === sc) || model.years.some(year => row[year] !== null && row[year] !== undefined));
    }

    static initEvents(owner, config, model) {
        $('#casePicker').off('click').on('click', '.selectCS', event => {
            event.preventDefault(); event.stopImmediatePropagation();
            const name = $(event.currentTarget).attr('data-ps');
            Html.updateCasePicker(name); this.refresh(owner, config, name);
            Message.smallBoxConfirmation('Confirmation!', 'Model ' + name + ' selected!', 3500);
        });
        $(config.save).off('click').on('click', event => {
            event.preventDefault(); event.stopImmediatePropagation();
            const param = $('#osy-ryt').val(), saveData = {};
            $.each(model.gridData[param], (id, obj) => {
                if (!saveData[obj.ScId]) saveData[obj.ScId] = [];
                const row = {};
                config.keys.forEach(key => { row[key] = obj[key]; });
                model.years.forEach(year => { row[year] = obj[year]; });
                saveData[obj.ScId].push(row);
            });
            Osemosys.updateData(saveData, param, config.file).then(response => {
                Message.bigBoxSuccess('Model message', response.message, 3000);
                if (Base.AWS_SYNC == 1) Base.updateSync(model.casename, config.file);
            }).catch(error => Message.bigBoxDanger('Error message', error, null));
        });
        $('#osy-ryt').off('change').on('change', function () {
            if (!SharedParameterGrid.ensureRows(owner, config, model.casename, model.parameterData || {}, this.value)) return;
            Html.title(model.casename, model.PARAMNAMES[this.value], GROUPNAMES[model.group]);
            model.param = this.value; owner.grid.setRows(model.gridData[model.param]);
            SharedParameterGrid.applyFilter(owner, model);
            SharedParameterGrid.renderChart(owner, config, model);
            $('#definition').html(`${DEF[model.group][model.param].definition}`);
        });
        $('#osy-scenarios').off('click').on('click', event => { event.preventDefault(); event.stopImmediatePropagation(); });
        $('#osy-openScData').off('click').on('click', event => { event.preventDefault(); SharedParameterGrid.applyFilter(owner, model, $('#osy-scenarios').val()); });
        $('#osy-hideScData').off('click').on('click', event => { event.preventDefault(); Html.lblScenario(model.scenariosCount); SharedParameterGrid.applyFilter(owner, model); });
        $('#osy-removeScData').off('click').on('click', event => {
            event.preventDefault(); const sc = $('#osy-scenarios').val();
            model.gridData[model.param].forEach(row => { if (row.Sc === sc) model.years.forEach(year => { row[year] = null; }); });
            owner.grid.setRows(model.gridData[model.param]); Html.lblScenario(model.scenariosCount); SharedParameterGrid.applyFilter(owner, model); SharedParameterGrid.renderChart(owner, config, model);
        });
        $('.switchChart').off('click').on('click', event => {
            event.preventDefault();
            const requested = $(event.currentTarget).attr('data-chartType');
            owner.chartType = requested === 'line' ? 'line' : 'bar';
            owner.stacked = requested === 'stackedcolumn';
            SharedParameterGrid.renderChart(owner, config, model);
        });
        $('.toggleLabels').off('click').on('click', event => { event.preventDefault(); owner.labels = !owner.labels; SharedParameterGrid.renderChart(owner, config, model); });
        $('#exportPng').off('click').on('click', () => {
            if (!owner.chart) return;
            const link = document.createElement('a'); link.download = config.group + '.png';
            link.href = owner.chart.getDataURL({ type: 'png', pixelRatio: 2, backgroundColor: '#fff' }); link.click();
        });
        let compact = true;
        $('#resizeColumns').off('click').on('click', () => { owner.grid.fitColumns(compact ? config.labels : undefined); compact = !compact; });
        $('#xlsAll').off('click').on('click', event => {
            event.preventDefault();
            const data = JSON.parse(JSON.stringify(owner.grid.visibleRows(), config.csv.concat(model.years)));
            Base.prepareCSV(model.casename, data).then(response => { Message.smallBoxInfo('Case study message', response.message, 3000); $('#csvDownload').trigger('click'); window.location = $('#csvDownload').attr('href'); }).catch(error => Message.bigBoxDanger('Error message', error, null));
        });
        $('#decUp').off('click').on('click', event => { event.preventDefault(); model.d = DataGrid.clampDecimals(model.d + 1); owner.grid.setDecimals(model.d); });
        $('#decDown').off('click').on('click', event => { event.preventDefault(); model.d = DataGrid.clampDecimals(model.d - 1); owner.grid.setDecimals(model.d); });
        $('#showLog').off('click').on('click', event => { event.preventDefault(); $('#definition').html(`${DEF[model.group][model.param].definition}`).toggle('slow'); });
        Message.loaderEnd();
    }
}
