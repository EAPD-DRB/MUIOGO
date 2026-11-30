import { Message } from "../../Classes/Message.Class.js";
import { Base } from "../../Classes/Base.Class.js";
import { Html } from "../../Classes/Html.Class.js";
import { DataGrid } from "../../Classes/DataGrid.Class.js";
import { Osemosys } from "../../Classes/Osemosys.Class.js";
import { GROUPNAMES } from "../../Classes/Const.Class.js";
import { DEF } from "../../Classes/Definition.Class.js";
import { MessageSelect } from "./MessageSelect.js";

export class SharedParameterGrid {
    static onLoad(owner, config, group, param) {
        Message.loaderStart('Loading data...');
        Base.getSession().then(response => {
            const casename = response.session;
            if (!casename) { Message.loaderEnd(); MessageSelect.init(name => this.refresh(owner, config, name)); return null; }
            return Promise.all([casename, Osemosys.getData(casename, 'genData.json'), Osemosys.getParamFile(), Osemosys.getData(casename, config.file)]);
        }).then(data => {
            if (!data) return;
            const [casename, genData, PARAMETERS, parameterData] = data;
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
            const model = new config.Model(name, genData, parameterData, config.group, PARAMETERS, PARAMETERS[config.group][0].id);
            this.initPage(owner, config, model);
            this.initEvents(owner, config, model);
        }).catch(error => { Message.loaderEnd(); Message.warning(error); });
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
            onInvalid: message => Message.smallBoxWarning('Validation', message, 3000)
        });
        if (model.scenariosCount > 1) {
            Html.lblScenario(model.scenariosCount);
            Html.ddlScenarios(model.scenarios, model.scenarios[1].ScenarioId);
            this.applyFilter(owner, model);
        }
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
            Html.title(model.casename, model.PARAMNAMES[this.value], GROUPNAMES[model.group]);
            model.param = this.value; owner.grid.setRows(model.gridData[model.param]);
            SharedParameterGrid.applyFilter(owner, model);
            $('#definition').html(`${DEF[model.group][model.param].definition}`);
        });
        $('#osy-scenarios').off('click').on('click', event => { event.preventDefault(); event.stopImmediatePropagation(); });
        $('#osy-openScData').off('click').on('click', event => { event.preventDefault(); SharedParameterGrid.applyFilter(owner, model, $('#osy-scenarios').val()); });
        $('#osy-hideScData').off('click').on('click', event => { event.preventDefault(); Html.lblScenario(model.scenariosCount); SharedParameterGrid.applyFilter(owner, model); });
        $('#osy-removeScData').off('click').on('click', event => {
            event.preventDefault(); const sc = $('#osy-scenarios').val();
            model.gridData[model.param].forEach(row => { if (row.Sc === sc) model.years.forEach(year => { row[year] = null; }); });
            owner.grid.setRows(model.gridData[model.param]); Html.lblScenario(model.scenariosCount); SharedParameterGrid.applyFilter(owner, model);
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
