import { DataModel } from "../../Classes/DataModel.Class.js";
export class Model {
    constructor(casename, genData, data, group, PARAMETERS, param) {
        this.d = 3; this.param = param;
        if (!casename) { this.casename = null; return; }
        const years = genData['osy-years'], scenarios = genData['osy-scenarios'], scClass = {};
        $.each(scenarios, (id, obj) => { scClass[obj.ScenarioId] = 'SC_' + id; });
        const nullable = row => row.ScId !== 'SC_0';
        const validate = value => value >= 0 ? null : 'Value must be positive!';
        const columns = [
            { title: 'Scenario', field: 'Sc', frozen: true, sortable: true, widthGrow: 1, minWidth: 70, tooltipField: 'ScDesc' },
            { title: 'Technology', field: 'Tech', frozen: true, sortable: true, menu: true, widthGrow: 1.4, minWidth: 90, tooltipField: 'TechDesc' },
            { title: 'Commodity', field: 'Comm', frozen: true, sortable: true, menu: true, widthGrow: 1.3, minWidth: 85, tooltipField: 'CommDesc' },
            { title: 'Unit', field: 'UnitId', frozen: true, hozAlign: 'center', widthGrow: 0.8, minWidth: 55, html: true }
        ];
        $.each(years, (id, year) => columns.push({ title: year, field: year, widthGrow: 1, minWidth: 55, number: { nullable, validate } }));
        Object.assign(this, { casename, years, scenarios, scenariosCount: scenarios.length, columns, rowClass: row => scClass[row.ScId],
            gridData: DataModel.RYTCgrid(genData, data), genData, PARAMNAMES: DataModel.ParamName(PARAMETERS[group]), group, PARAMETERS });
    }
}
