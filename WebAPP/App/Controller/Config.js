import { Message } from "../../Classes/Message.Class.js";
import { Base } from "../../Classes/Base.Class.js";
import { SyncS3 } from "../../Classes/SyncS3.Class.js";
import { Html } from "../../Classes/Html.Class.js";
import { DataGrid } from "../../Classes/DataGrid.Class.js";
import { SortableList } from "../../Classes/SortableList.Class.js";
import { Model } from "../Model/Config.Model.js";
import { Osemosys } from "../../Classes/Osemosys.Class.js";
import { UNITDEFINITION } from "../../Classes/Const.Class.js";
import { Sidebar } from "./Sidebar.js";

export default class Config {
    static onLoad() {
        this.load().catch(error => Message.warning(error));
    }

    static load(casename = null) {
        const session = casename ? Base.setSession(casename).then(() => casename) : Base.getSession().then(response => response.session);
        return session.then(name => Promise.all([
            name, Osemosys.getParamFile(), Osemosys.getParamFile('Variables.json'),
            Osemosys.getParamFile('Duals.json'), Osemosys.getParamFile('Indicators.json')
        ])).then(data => {
            const model = new Model(...data);
            this.initPage(model);
            this.initEvents(model);
        });
    }

    static initPage(model) {
        Message.clearMessages();
        Html.title(model.casename, 'Parameters, Variables, Duals, Indicators', 'Year, technology, commodity, emission...');
        Html.renderCounters(model);
        this.destroyGrids();
        const unitAction = kind => ({
            html: '<span class="btn btn-white btn-default updateRule"><i class="fa fa-pencil-square-o fa-lg primary"></i> Update rule</span>',
            onClick: row => this.openUnitRule(model, kind, row)
        });
        const common = (groupTitle, action) => [
            { title: groupTitle, field: 'groupName', widthGrow: 2, sortable: true, menu: true },
            { title: 'NAME', field: 'value', widthGrow: 4, sortable: true, menu: true },
            { title: 'UNIT', field: 'unit', widthGrow: 2, html: true },
            { title: 'UNIT RULE', field: '_unitAction', widthGrow: 1, action }
        ];
        this.paramGrid = this.makeGrid('#osy-gridParam', model.gridParamData, [
            { title: 'PARAMETER GROUP', field: 'groupName', widthGrow: 2, sortable: true, menu: true },
            { title: 'PARAMETER NAME', field: 'value', widthGrow: 4, sortable: true, menu: true },
            { title: 'DEFAULT VALUE', field: 'default', widthGrow: 1.5, number: { nullable: () => false, validate: () => null } },
            { title: 'UNIT', field: 'unit', widthGrow: 1.5, html: true },
            { title: 'UNIT RULE', field: '_unitAction', widthGrow: 1, action: unitAction('Params') }
        ]);
        this.varGrid = this.makeGrid('#osy-gridVar', model.gridVarData, common('VARIABLE GROUP', unitAction('Vars')));
        this.dualGrid = this.makeGrid('#osy-gridDual', model.gridDualData, common('DUAL GROUP', unitAction('Duals')));
        this.indicatorGrid = this.makeGrid('#osy-gridIndicator', model.gridIndicatorData, [
            { title: 'INDICATOR GROUP', field: 'groupName', widthGrow: 1.5, sortable: true, menu: true },
            { title: 'INDICATOR NAME', field: 'value', widthGrow: 2, sortable: true, menu: true },
            { title: 'FORMULA', field: 'formula', widthGrow: 3 },
            { title: 'UNIT', field: 'unit', widthGrow: 1.5, html: true },
            { title: 'UNIT RULE', field: '_unitAction', widthGrow: 1, action: unitAction('Indicators') }
        ]);
    }

    static makeGrid(selector, rows, columns) {
        return new DataGrid(selector, {
            rows, columns, key: row => `${row.groupId}|${row.id}`,
            layout: 'fitColumns', rangeSelection: false,
            onInvalid: message => Message.smallBoxWarning('Validation', message, 3000)
        });
    }

    static destroyGrids() {
        ['paramGrid', 'varGrid', 'dualGrid', 'indicatorGrid'].forEach(name => {
            if (this[name]) this[name].destroy();
            this[name] = null;
        });
    }

    static gridFor(kind) {
        return { Params: this.paramGrid, Vars: this.varGrid, Duals: this.dualGrid, Indicators: this.indicatorGrid }[kind];
    }

    static rowsFor(model, kind) {
        return { Params: model.gridParamData, Vars: model.gridVarData, Duals: model.gridDualData, Indicators: model.gridIndicatorData }[kind];
    }

    static openUnitRule(model, kind, row) {
        model.tab = kind;
        model.selectedRuleRow = row;
        const names = { Params: model.GROUPNAMES, Vars: model.RESULTGROUPNAMES, Duals: model.RESULTGROUPNAMES, Indicators: model.RESULTGROUPNAMES };
        $('#unitTitle').html(`<h6><i class="fa-fw fa fa-tags"></i><strong>RULE</strong> ${row.value}<small> [${names[kind][row.groupId] || row.groupName}]</small></h6>`);
        $('#ruleResult').html(`<h6><i class="fa-fw fa fa-tags"></i><strong>Result formula for</strong> ${row.value}<small> [${names[kind][row.groupId] || row.groupName}]</small></h6>`);
        Html.renderUnitRules(row.unitRule, model.unitsDef);
        SortableList.connect(['#osy-unitRuleSort1', '#osy-unitRuleSort2']);
        this.showUnitFormula();
        $('#osy-unitRule').modal('show');
    }

    static sortableIds(selector) {
        return SortableList.ids(selector);
    }

    static showUnitFormula() {
        const text = this.sortableIds('#osy-unitRuleSort2').map(id => UNITDEFINITION[id].name).join('');
        $('#ruleFormula').html(`<p>${text}</p>`).show();
    }

    static saveUnitRule(model) {
        const row = model.selectedRuleRow;
        if (!row) return;
        row.unitRule = { cat: this.sortableIds('#osy-unitRuleSort2').map(id => UNITDEFINITION[id].val) };
        row.unit = jsonLogic.apply(row.unitRule, model.unitsDef);
        this.gridFor(model.tab).setRows(this.rowsFor(model, model.tab));
        Message.smallBoxInfo('Rule updated for ', row.value, 3000);
        $('#osy-unitRule').modal('hide');
    }

    static grouped(rows, fields) {
        const result = {};
        rows.forEach(source => {
            if (!result[source.groupId]) result[source.groupId] = [];
            const row = {};
            fields.forEach(field => { row[field] = source[field]; });
            result[source.groupId].push(row);
        });
        return result;
    }

    static save(model) {
        const params = this.grouped(model.gridParamData, ['id', 'value', 'name', 'default', 'enable', 'menu', 'setrelation', 'unitRule']);
        const variables = this.grouped(model.gridVarData, ['id', 'value', 'name', 'setrelation', 'unitRule']);
        const duals = this.grouped(model.gridDualData, ['id', 'value', 'name', 'setrelation', 'unitRule']);
        const indicators = this.grouped(model.gridIndicatorData, ['id', 'value', 'name', 'setrelation', 'unitRule', 'formulaRule']);
        Osemosys.saveParamFile(params, variables, duals, indicators).then(response => {
            Message.bigBoxSuccess('Model message', response.message, 3000);
            if (Base.AWS_SYNC == 1) SyncS3.updateSyncParamFile();
        }).catch(error => Message.bigBoxDanger('Error message', error, null));
    }

    static initEvents(model) {
        $('#casePicker').off('click').on('click', '.selectCS', event => {
            event.preventDefault(); event.stopImmediatePropagation();
            const casename = $(event.currentTarget).attr('data-ps');
            Html.updateCasePicker(casename); Sidebar.Reload(casename); this.load(casename);
            Message.smallBoxConfirmation('Confirmation!', 'Model ' + casename + ' selected!', 3500);
        });
        $('#osy-saveData').off('click').on('click', event => { event.preventDefault(); event.stopImmediatePropagation(); this.save(model); });
        $('.nav-tabs li a').off('click.config').on('click.config', event => {
            model.tab = $(event.currentTarget).attr('id');
            setTimeout(() => { const grid = this.gridFor(model.tab); if (grid) grid.refresh(); }, 0);
        });
        $('#btnSaveRule').off('click').on('click', () => this.saveUnitRule(model));
        $('#osy-unitRuleSort1, #osy-unitRuleSort2').off('.config').on('sortchange.config', () => this.showUnitFormula());
    }
}
