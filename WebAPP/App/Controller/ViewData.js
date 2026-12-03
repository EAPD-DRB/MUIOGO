import { Message } from "../../Classes/Message.Class.js";
import { Base } from "../../Classes/Base.Class.js";
import { Html } from "../../Classes/Html.Class.js";
import { DataGrid } from "../../Classes/DataGrid.Class.js";
import { Model } from "../Model/ViewData.Model.js";
import { Osemosys } from "../../Classes/Osemosys.Class.js";
import { DEF } from "../../Classes/Definition.Class.js";
import { MessageSelect } from "./MessageSelect.js";

export default class ViewData {
    static identityFields = ['ScId', 'groupId', 'param', 'TechId', 'CommId', 'EmisId', 'TsId', 'MoId', 'ConId'];

    static normalize(value) {
        return value == null || value === '' ? '' : String(value);
    }

    static rowKey(row) {
        return this.identityFields.map(field => this.normalize(row[field])).join('|');
    }

    static sameCell(record, selected) {
        return this.identityFields.every(key => this.normalize(record[key]) === this.normalize(selected[key]));
    }

    static onLoad() {
        Message.loaderStart('Loading data...');
        Base.getSession().then(response => {
            if (!response.session) { Message.loaderEnd(); MessageSelect.init(name => this.refreshPage(name)); return null; }
            return this.fetch(response.session);
        }).then(data => { if (data) this.open(data); }).catch(error => { Message.loaderEnd(); Message.warning(error); });
    }

    static fetch(casename) {
        return Promise.all([
            casename, Osemosys.getData(casename, 'genData.json'), Osemosys.viewData(casename),
            Osemosys.viewTEData(casename), Osemosys.getParamFile()
        ]);
    }

    static refreshPage(casename) {
        Message.loaderStart('Loading data...');
        Pace.restart();
        Base.setSession(casename).then(() => this.fetch(casename)).then(data => this.open(data))
            .catch(error => { Message.loaderEnd(); Message.warning(error); });
    }

    static open(data) {
        const model = new Model(...data);
        this.initPage(model);
        this.initEvents(model);
    }

    static numberSpec() {
        return { nullable: () => true, validate: value => value < 0 ? 'Value must be positive!' : null };
    }

    static initPage(model) {
        Message.clearMessages();
        Html.title(model.casename, 'View input data', 'Technologies, commodities, emissions');
        Html.ddlTechs(model.techs, model.techs[0].TechId);
        if (this.grid) this.grid.destroy();
        if (this.scalarGrid) this.scalarGrid.destroy();
        const rowClass = row => 'SC_' + model.scenarios.findIndex(sc => sc.ScenarioId === row.ScId);
        const labels = [
            { title: 'SCENARIO', field: 'Sc', minWidth: 90 },
            { title: 'PARAMETER NAME', field: 'paramName', minWidth: 160 },
            { title: 'UNIT', field: 'UnitId', minWidth: 80, html: true },
            { title: 'TECHNOLOGY', field: 'TechName', minWidth: 100 },
            { title: 'COMMODITY', field: 'CommName', minWidth: 100 },
            { title: 'EMISSION', field: 'EmisName', minWidth: 100 },
            { title: 'CONSTRAINT', field: 'ConName', minWidth: 100 },
            { title: 'TIMESLICE', field: 'Ts', minWidth: 80 },
            { title: 'MoO', field: 'MoId', minWidth: 55 }
        ];
        const years = model.years.map(year => ({ title: year, field: year, minWidth: 75, number: this.numberSpec() }));
        this.grid = new DataGrid('#osy-gridViewData', {
            rows: model.gridData.Tech[model.techs[0].TechId], columns: labels.concat(years),
            key: row => this.rowKey(row), decimals: model.d, layout: 'fitData', rangeSelection: false,
            rowClass, onChange: (row, field, value) => this.saveAnnual(model, row, field, value),
            onInvalid: message => Message.smallBoxWarning('Validation', message, 3000)
        });
        this.scalarGrid = new DataGrid('#osy-gridRT', {
            rows: model.gridRTData.Tech[model.techs[0].TechId],
            columns: [
                { title: 'SCENARIO', field: 'Sc', minWidth: 90 },
                { title: 'PARAMETER NAME', field: 'paramName', minWidth: 160 },
                { title: 'UNIT', field: 'UnitId', minWidth: 80, html: true },
                { title: 'Value', field: 'value', minWidth: 100, number: this.numberSpec() }
            ],
            key: row => this.rowKey(row), decimals: model.d, layout: 'fitColumns', height: 200,
            rangeSelection: false, rowClass,
            onChange: (row, field, value) => this.saveScalar(model, row, value),
            onInvalid: message => Message.smallBoxWarning('Validation', message, 3000)
        });
        model.dataType = 'Tech';
        model.entity = model.techs[0].TechId;
        this.applyFilters(model);
        this.setVisibleEntityColumn(model.dataType);
        Message.loaderEnd();
    }

    static rows(model, scalar = false) {
        const source = scalar ? model.gridRTData : model.gridData;
        return (source[model.dataType] && source[model.dataType][model.entity]) || [];
    }

    static applyFilters(model) {
        this.grid.setRowFilter(row => model.years.some(year => row[year] !== null && row[year] !== undefined));
        this.scalarGrid.setRowFilter(row => row.value !== null && row.value !== undefined);
    }

    static setVisibleEntityColumn(type) {
        const fields = { Tech: 'TechName', Comm: 'CommName', Emi: 'EmisName' };
        Object.entries(fields).forEach(([kind, field]) => {
            const column = this.grid.table.getColumn(field);
            if (column) { if (kind === type) column.hide(); else column.show(); }
        });
    }

    static select(model, type, entity) {
        model.dataType = type;
        model.entity = entity;
        this.grid.setRows(this.rows(model));
        this.scalarGrid.setRows(this.rows(model, true));
        this.applyFilters(model);
        this.setVisibleEntityColumn(type);
        $('#gridRT').toggle(type !== 'Comm');
    }

    static saveAnnual(model, row, year, value) {
        if (!model.years.includes(year)) return;
        Pace.restart();
        Osemosys.updateViewData(model.casename, year, row.ScId, row.groupId, row.param, row.TechId,
            row.CommId, row.EmisId, row.TsId, value, row.MoId, row.ConId).then(response => {
            Message.bigBoxSuccess('Model message', response.message, 3000);
            if (Base.AWS_SYNC == 1) Base.updateSync(model.casename, row.groupId + '.json');
        }).catch(error => Message.bigBoxDanger('Error message', error, null));
    }

    static saveScalar(model, row, value) {
        Pace.restart();
        const tech = model.dataType === 'Tech' ? model.entity : null;
        const emission = model.dataType === 'Emi' ? model.entity : null;
        Osemosys.updateTEViewData(model.casename, row.ScId, row.groupId, row.param, tech, emission, value)
            .then(response => {
                Message.bigBoxSuccess('Model message', response.message, 3000);
                if (Base.AWS_SYNC == 1) Base.updateSync(model.casename, row.groupId + '.json');
            }).catch(error => Message.bigBoxDanger('Error message', error, null));
    }

    static initEvents(model) {
        $('#casePicker').off('click').on('click', '.selectCS', event => {
            event.preventDefault(); event.stopImmediatePropagation();
            const casename = $(event.currentTarget).attr('data-ps');
            Html.updateCasePicker(casename); this.refreshPage(casename);
            Message.smallBoxConfirmation('Confirmation!', 'Model ' + casename + ' selected!', 3500);
        });
        $('input[type=radio][name=bytype]').off('change').on('change', event => {
            const type = event.currentTarget.value;
            $('#osy-techs').toggle(type === 'Tech'); $('#osy-comms').toggle(type === 'Comm'); $('#osy-emis').toggle(type === 'Emi');
            if (type === 'Tech') { Html.ddlTechs(model.techs, model.techs[0].TechId); this.select(model, type, model.techs[0].TechId); }
            if (type === 'Comm') { Html.ddlComms(model.comms, model.comms[0].CommId); this.select(model, type, model.comms[0].CommId); }
            if (type === 'Emi') { Html.ddlEmis(model.emis, model.emis[0].EmisId); this.select(model, type, model.emis[0].EmisId); }
        });
        $('#osy-techs').off('change').on('change', event => { this.select(model, 'Tech', event.currentTarget.value); Message.smallBoxConfirmation('Confirmation!', 'Technology selected!', 3500); });
        $('#osy-comms').off('change').on('change', event => { this.select(model, 'Comm', event.currentTarget.value); Message.smallBoxConfirmation('Confirmation!', 'Commodity selected!', 3500); });
        $('#osy-emis').off('change').on('change', event => { this.select(model, 'Emi', event.currentTarget.value); Message.smallBoxConfirmation('Confirmation!', 'Emission selected!', 3500); });
        $('#resizeColumns').off('click').on('click', () => { this.grid.fitColumns(); this.scalarGrid.fitColumns(); });
        $('#xlsAll').off('click').on('click', event => {
            event.preventDefault();
            const fields = ['Sc', 'paramName', 'UnitId', 'TechName', 'CommName', 'EmisName', 'ConName', 'Ts', 'MoId'].concat(model.years);
            const data = this.grid.visibleRows().map(source => Object.fromEntries(fields.map(field => [field, source[field]])));
            Base.prepareCSV(model.casename, data).then(response => {
                Message.smallBoxInfo('Case study message', response.message, 3000);
                $('#csvDownload').trigger('click'); window.location = $('#csvDownload').attr('href');
            }).catch(error => Message.bigBoxDanger('Error message', error, null));
        });
        $('#decUp').off('click').on('click', event => { event.preventDefault(); model.d = DataGrid.clampDecimals(model.d + 1); this.grid.setDecimals(model.d); this.scalarGrid.setDecimals(model.d); });
        $('#decDown').off('click').on('click', event => { event.preventDefault(); model.d = DataGrid.clampDecimals(model.d - 1); this.grid.setDecimals(model.d); this.scalarGrid.setDecimals(model.d); });
        $('#showLog').off('click').on('click', event => {
            event.preventDefault(); $('#definition').html(`<h5>${DEF[model.group].title}</h5>${DEF[model.group].definition}`).toggle('slow');
        });
    }
}
