import { Message } from "../../Classes/Message.Class.js";
import { Base } from "../../Classes/Base.Class.js";
import { Html } from "../../Classes/Html.Class.js";
import { DataGrid } from "../../Classes/DataGrid.Class.js";
import { Osemosys } from "../../Classes/Osemosys.Class.js";
import { GROUPNAMES } from "../../Classes/Const.Class.js";
import { DEF } from "../../Classes/Definition.Class.js";
import { Model } from "../Model/RYTE.Model.js";
import { MessageSelect } from "./MessageSelect.js";
import { SharedParameterGrid } from "./SharedParameterGrid.js";

export default class RYTE {
    static onLoad(group, param) {
        this.load(group, param).catch(error => this.handleError(error));
    }

    static load(group, param, casename = null) {
        Message.loaderStart('Loading data...');
        const session = casename ? Base.setSession(casename).then(() => ({ session: casename })) : Base.getSession();
        return session.then(response => {
            const name = response.session;
            if (!name) throw { status_code: 'CaseError', message: 'There is no model selected!' };
            return Promise.all([
                name, Osemosys.getData(name, 'genData.json'), Osemosys.getParamFile(), Osemosys.getData(name, 'RYTE.json')
            ]);
        }).then(([name, genData, PARAMETERS, data]) => {
            const selected = param || PARAMETERS.RYTE[0].id;
            if (!data[selected] || !data[selected].SC_0 || data[selected].SC_0.length === 0) {
                throw { status_code: 'ActivityError', message: 'There is no activity defined!', casename: name };
            }
            const model = new Model(name, genData, data, group || 'RYTE', PARAMETERS, selected);
            this.open(model);
        });
    }

    static handleError(error) {
        Message.loaderEnd();
        if (error.status_code === 'CaseError') MessageSelect.init(name => this.load('RYTE', null, name).catch(item => this.handleError(item)));
        else if (error.status_code === 'ActivityError') MessageSelect.activity(name => this.load('RYTE', null, name).catch(item => this.handleError(item)), error.casename);
        Message.warning(error.message || error);
    }

    static open(model) {
        Message.clearMessages();
        Html.title(model.casename, model.PARAMNAMES[model.param], GROUPNAMES[model.group]);
        Html.ddlParams(model.PARAMETERS.RYTE, model.param);
        Html.ddlTechs(model.techs, model.techs[0].TechId);
        Html.ddlEmis(model.emis[model.techs[0].TechId], model.emis[model.techs[0].TechId][0].EmisId);
        if (this.grid) this.grid.destroy();
        this.grid = new DataGrid('#osy-gridRYTE', {
            rows: model.gridData[model.param], columns: model.columns,
            key: row => [row.ScId, row.TechId, row.EmisId].join('|'),
            layout: 'fitColumns', decimals: model.d, rowClass: model.rowClass,
            onChange: () => this.renderChart(model),
            onInvalid: message => Message.smallBoxWarning('Validation', message, 3000)
        });
        if (model.scenariosCount > 1) {
            $('#scCommand').show();
            Html.ddlScenarios(model.scenarios, model.scenarios[1].ScenarioId);
            Html.ddlTechNames(model.techs, model.techs[0].TechId);
            Html.ddlEmiNames(model.emis[model.techs[0].TechId], model.emis[model.techs[0].TechId][0].EmisId);
        }
        this.applyFilter(model);
        SharedParameterGrid.loadEcharts().then(() => this.renderChart(model)).catch(error => Message.warning(error));
        this.events(model);
        Message.loaderEnd();
    }

    static applyFilter(model, selection = null) {
        this.grid.setRowFilter(row => {
            const selected = selection && row.Sc === selection.sc && row.Tech === selection.tech && row.Emis === selection.emis;
            return selected || model.years.some(year => row[year] !== null && row[year] !== undefined);
        });
    }

    static renderChart(model) {
        if (!window.echarts) return;
        const element = document.querySelector('#osy-chartRYTE');
        if (!element) return;
        if (this.chart && this.chart.getDom() !== element) { this.chart.dispose(); this.chart = null; }
        if (!this.chart) this.chart = window.echarts.init(element, null, { renderer: 'canvas' });
        const tech = $('#osy-techs').val() || model.techs[0].TechId;
        const emi = $('#osy-emis').val() || model.emis[tech][0].EmisId;
        const rows = model.gridData[model.param];
        const type = this.chartType || 'bar';
        this.chart.setOption({
            animation: true, tooltip: { trigger: 'axis' }, legend: {},
            grid: { left: 45, right: 20, top: 35, bottom: 50, containLabel: true },
            xAxis: { type: 'category', data: model.years }, yAxis: { type: 'value', min: 0 },
            series: model.scenarios.map(scenario => {
                const row = rows.find(item => item.ScId === scenario.ScenarioId && item.TechId === tech && item.EmisId === emi) || {};
                return {
                    name: scenario.Scenario, type, stack: this.stacked ? 'total' : undefined,
                    label: { show: this.labels === true, position: type === 'line' ? 'top' : 'inside' },
                    data: model.years.map(year => row[year] == null ? 0 : row[year])
                };
            })
        }, true);
    }

    static events(model) {
        $('#casePicker').off('click').on('click', '.selectCS', event => {
            event.preventDefault();
            const name = $(event.currentTarget).attr('data-ps'); Html.updateCasePicker(name);
            this.load('RYTE', null, name).catch(error => this.handleError(error));
            Message.smallBoxConfirmation('Confirmation!', 'Model ' + name + ' selected!', 3500);
        });
        $('#osy-saveRYTEdata').off('click').on('click', event => {
            event.preventDefault(); const saveData = {};
            model.gridData[model.param].forEach(source => {
                const row = { TechId: source.TechId, EmisId: source.EmisId };
                model.years.forEach(year => { row[year] = source[year]; });
                if (!saveData[source.ScId]) saveData[source.ScId] = [];
                saveData[source.ScId].push(row);
            });
            Osemosys.updateData(saveData, model.param, 'RYTE.json').then(response => {
                Message.bigBoxSuccess('Model message', response.message, 3000);
                if (Base.AWS_SYNC == 1) Base.updateSync(model.casename, 'RYTE.json');
            }).catch(error => Message.bigBoxDanger('Error message', error, null));
        });
        $('#osy-ryt').off('change').on('change', function () {
            model.param = this.value; RYTE.grid.setRows(model.gridData[model.param]); RYTE.applyFilter(model);
            Html.title(model.casename, model.PARAMNAMES[model.param], GROUPNAMES[model.group]);
            $('#definition').html(`${DEF[model.group][model.param].definition}`); RYTE.renderChart(model);
        });
        $('#osy-techs').off('change').on('change', function () {
            Html.ddlEmis(model.emis[this.value], model.emis[this.value][0].EmisId); RYTE.renderChart(model);
        });
        $('#osy-emis').off('change').on('change', () => this.renderChart(model));
        $('#osy-techNames').off('change').on('change', function () {
            const tech = model.techIds[this.value]; Html.ddlEmiNames(model.emis[tech], model.emis[tech][0].EmisId);
        });
        $('#osy-openScData').off('click').on('click', event => {
            event.preventDefault(); this.applyFilter(model, { sc: $('#osy-scenarios').val(), tech: $('#osy-techNames').val(), emis: $('#osy-emiNames').val() });
        });
        $('#osy-removeScData').off('click').on('click', event => {
            event.preventDefault();
            const sc = $('#osy-scenarios').val(), tech = $('#osy-techNames').val(), emis = $('#osy-emiNames').val();
            model.gridData[model.param].filter(row => row.Sc === sc && row.Tech === tech && row.Emis === emis)
                .forEach(row => model.years.forEach(year => { row[year] = null; }));
            this.grid.setRows(model.gridData[model.param]); this.applyFilter(model); this.renderChart(model);
        });
        $('.switchChart').off('click').on('click', event => {
            event.preventDefault(); const requested = $(event.currentTarget).attr('data-chartType');
            this.chartType = requested === 'line' ? 'line' : 'bar'; this.stacked = requested === 'stackedcolumn'; this.renderChart(model);
        });
        $('.toggleLabels').off('click').on('click', event => { event.preventDefault(); this.labels = !this.labels; this.renderChart(model); });
        $('#exportPng').off('click').on('click', () => {
            if (!this.chart) return; const link = document.createElement('a'); link.download = 'RYTE.png';
            link.href = this.chart.getDataURL({ type: 'png', pixelRatio: 2, backgroundColor: '#fff' }); link.click();
        });
        let compact = true;
        $('#resizeColumns').off('click').on('click', () => { this.grid.fitColumns(compact ? ['Sc', 'Tech', 'Emis'] : undefined); compact = !compact; });
        $('#xlsAll').off('click').on('click', event => {
            event.preventDefault(); const data = JSON.parse(JSON.stringify(this.grid.visibleRows(), ['Sc', 'Tech', 'Emis'].concat(model.years)));
            Base.prepareCSV(model.casename, data).then(response => {
                Message.smallBoxInfo('Case study message', response.message, 3000); $('#csvDownload').trigger('click'); window.location = $('#csvDownload').attr('href');
            }).catch(error => Message.bigBoxDanger('Error message', error, null));
        });
        $('#decUp').off('click').on('click', event => { event.preventDefault(); model.d = DataGrid.clampDecimals(model.d + 1); this.grid.setDecimals(model.d); });
        $('#decDown').off('click').on('click', event => { event.preventDefault(); model.d = DataGrid.clampDecimals(model.d - 1); this.grid.setDecimals(model.d); });
        $('#showLog').off('click').on('click', event => { event.preventDefault(); $('#definition').html(`${DEF[model.group][model.param].definition}`).toggle('slow'); });
    }
}
