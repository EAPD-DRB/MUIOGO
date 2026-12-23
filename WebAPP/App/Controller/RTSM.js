import { Message } from "../../Classes/Message.Class.js";
import { Base } from "../../Classes/Base.Class.js";
import { Html } from "../../Classes/Html.Class.js";
import { Model } from "../Model/RTSM.Model.js";
import { DataGrid } from "../../Classes/DataGrid.Class.js";
import { Osemosys } from "../../Classes/Osemosys.Class.js";
import { GROUPNAMES } from "../../Classes/Const.Class.js";
import { DEF } from "../../Classes/Definition.Class.js";
import { MessageSelect } from "./MessageSelect.js";

export default class RTSM {
    static onLoad(group, param) { this.load(null, group, param); }

    static load(casename, group = 'RTSM', param = null) {
        Message.loaderStart('Loading data...');
        const session = casename ? Promise.resolve({ session: casename }) : Base.getSession();
        session.then(response => {
            const name = response.session;
            if (!name) throw { message: 'There is no model selected!', status_code: 'CaseError' };
            if (casename) return Base.setSession(name).then(() => name);
            return name;
        }).then(name => Promise.all([name, Osemosys.getData(name, 'genData.json'), Osemosys.getParamFile(), Osemosys.getData(name, 'RTSM.json'), Base.getCaseStudies()]))
        .then(data => {
            const [name, genData, PARAMETERS, parameterData, cases] = data;
            const selected = param || PARAMETERS.RTSM[0].id;
            if (!parameterData[selected].SC_0.length) throw { message: 'There is no activity defined!', status_code: 'ActivityError', casename: name };
            const model = new Model(name, genData, parameterData, group, PARAMETERS, selected, cases);
            this.initPage(model); this.initEvents(model);
        }).catch(error => {
            if (error.status_code === 'CaseError') MessageSelect.init(name => RTSM.load(name));
            else if (error.status_code === 'ActivityError') MessageSelect.activity(name => RTSM.load(name), error.casename);
            Message.loaderEnd(); Message.warning(error.message || error);
        });
    }

    static applyFilter(model, sc = null) {
        RTSM.grid.setRowFilter(row => (sc !== null && row.Sc === sc) || (row.Value !== null && row.Value !== undefined));
    }

    static initPage(model) {
        Message.clearMessages();
        Html.title(model.casename, model.PARAMNAMES[model.param], GROUPNAMES[model.group]);
        Html.ddlParams(model.PARAMETERS.RTSM, model.param);
        if (RTSM.grid) RTSM.grid.destroy();
        RTSM.grid = new DataGrid('#osy-gridRTSM', {
            rows: model.gridData[model.param], columns: model.columns,
            key: row => [row.ScId, row.TechId, row.StgId, row.MoId].join('|'),
            layout: 'fitColumns', decimals: model.d, rowClass: model.rowClass,
            onInvalid: message => Message.smallBoxWarning('Validation', message, 3000)
        });
        if (model.scenariosCount > 1) {
            Html.lblScenario(model.scenariosCount); Html.ddlScenarios(model.scenarios, model.scenarios[1].ScenarioId); RTSM.applyFilter(model);
        }
    }

    static initEvents(model) {
        $('#casePicker').off('click').on('click', '.selectCS', event => {
            event.preventDefault(); const name = $(event.currentTarget).attr('data-ps'); Html.updateCasePicker(name); RTSM.load(name);
        });
        $('#osy-saveRTSMdata').off('click').on('click', event => {
            event.preventDefault(); const param = $('#osy-ryt').val(), saveData = {};
            model.gridData[param].forEach(obj => {
                if (!saveData[obj.ScId]) saveData[obj.ScId] = [];
                saveData[obj.ScId].push({ TechId: obj.TechId, StgId: obj.StgId, MoId: obj.MoId, Value: obj.Value });
            });
            Osemosys.updateData(saveData, param, 'RTSM.json').then(response => {
                Message.bigBoxSuccess('Model message', response.message, 3000);
                if (Base.AWS_SYNC == 1) Base.updateSync(model.casename, 'RTSM.json');
            }).catch(error => Message.bigBoxDanger('Error message', error, null));
        });
        $('#osy-ryt').off('change').on('change', function () {
            Message.clearMessages();
            if (!model.RTSMdata[this.value].SC_0.length) { MessageSelect.activity(name => RTSM.load(name), model.casename); return; }
            model.param = this.value; Html.title(model.casename, model.PARAMNAMES[model.param], GROUPNAMES[model.group]);
            RTSM.grid.setRows(model.gridData[model.param]); RTSM.applyFilter(model); $('#definition').html(`${DEF[model.group][model.param].definition}`);
        });
        $('#osy-openScData').off('click').on('click', event => { event.preventDefault(); RTSM.applyFilter(model, $('#osy-scenarios').val()); });
        $('#osy-hideScData').off('click').on('click', event => { event.preventDefault(); Html.lblScenario(model.scenariosCount); RTSM.applyFilter(model); });
        $('#osy-removeScData').off('click').on('click', event => {
            event.preventDefault(); const sc = $('#osy-scenarios').val();
            model.gridData[model.param].forEach(row => { if (row.Sc === sc) row.Value = null; });
            RTSM.grid.setRows(model.gridData[model.param]); RTSM.applyFilter(model);
        });
        let compact = true;
        $('#resizeColumns').off('click').on('click', () => { RTSM.grid.fitColumns(compact ? ['Tech', 'Stg', 'MoId', 'Sc'] : undefined); compact = !compact; });
        $('#xlsAll').off('click').on('click', event => {
            event.preventDefault(); const data = JSON.parse(JSON.stringify(RTSM.grid.visibleRows(), ['Sc', 'Tech', 'Stg', 'MoId', 'UnitId', 'Value']));
            Base.prepareCSV(model.casename, data).then(() => { $('#csvDownload').trigger('click'); window.location = $('#csvDownload').attr('href'); });
        });
        $('#decUp').off('click').on('click', () => { model.d = DataGrid.clampDecimals(model.d + 1); RTSM.grid.setDecimals(model.d); });
        $('#decDown').off('click').on('click', () => { model.d = DataGrid.clampDecimals(model.d - 1); RTSM.grid.setDecimals(model.d); });
        $('#showLog').off('click').on('click', event => { event.preventDefault(); $('#definition').html(`${DEF[model.group][model.param].definition}`).toggle('slow'); });
        Message.loaderEnd();
    }
}
