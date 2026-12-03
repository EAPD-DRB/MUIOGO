import { DataModel } from "../../Classes/DataModel.Class.js";
export class Model {
    constructor(casename, genData, data, group, PARAMETERS, param) {
        this.d = 3;
        if (!casename) { Object.assign(this, { casename: null, years: null, columns: null, gridData: null, genData: null, param, PARAMNAMES: null, group, PARAMETERS }); return; }
        const years = genData['osy-years'], scenarios = genData['osy-scenarios'], scClass = {};
        $.each(scenarios, (id, obj) => { scClass[obj.ScenarioId] = 'SC_' + id; });
        const nullable = row => row.ScId !== 'SC_0';
        const validate = value => value >= 0 ? null : 'Value must be positive!';
        const columns = [
            { title: 'Scenario', field: 'Sc', frozen: true, sortable: true, widthGrow: 1.1, minWidth: 70, tooltipField: 'ScDesc' },
            { title: 'Season', field: 'Se', frozen: true, sortable: true, menu: true, widthGrow: 1.3, minWidth: 80, tooltipField: 'SeDesc' },
            { title: 'Day type', field: 'Dt', frozen: true, hozAlign: 'center', widthGrow: 1, minWidth: 70, tooltipField: 'DtDesc' },
            { title: 'Unit', field: 'UnitId', frozen: true, hozAlign: 'center', widthGrow: 0.8, minWidth: 55, html: true }
        ];
        $.each(years, (id, year) => columns.push({ title: year, field: year, widthGrow: 1, minWidth: 55, number: { nullable, validate } }));
        Object.assign(this, { casename, years, seasons: genData['osy-se'], scenarios, scenariosCount: scenarios.length, columns,
            rowClass: row => scClass[row.ScId], gridData: DataModel.RYSeDtgrid(genData, data, PARAMETERS), genData, param,
            PARAMNAMES: DataModel.ParamName(PARAMETERS[group]), group, PARAMETERS });
    }
}
