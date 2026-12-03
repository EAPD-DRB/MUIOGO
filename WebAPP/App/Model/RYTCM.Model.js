import { DataModel } from "../../Classes/DataModel.Class.js";
export class Model {
    constructor(casename, genData, data, group, PARAMETERS, param) {
        this.d = 3; this.param = param;
        if (!casename) { Object.assign(this, { casename: null, years: null, columns: null, gridData: null, genData: null, PARAMNAMES: null, group, PARAMETERS }); return; }
        const years = genData['osy-years'], scenarios = genData['osy-scenarios'], scClass = {};
        $.each(scenarios, (id, obj) => { scClass[obj.ScenarioId] = 'SC_' + id; });
        const nullable = row => row.ScId !== 'SC_0';
        const validate = value => value >= 0 ? null : 'Value must be positive!';
        const columns = [
            { title: 'Scenario', field: 'Sc', frozen: true, sortable: true, widthGrow: 1, minWidth: 70, tooltipField: 'ScDesc' },
            { title: 'Technology', field: 'Tech', frozen: true, sortable: true, menu: true, widthGrow: 1.4, minWidth: 90, tooltipField: 'TechDesc' },
            { title: 'Commodity', field: 'Comm', frozen: true, sortable: true, menu: true, widthGrow: 1.3, minWidth: 85, tooltipField: 'CommDesc' },
            { title: 'MoO', field: 'MoId', frozen: true, hozAlign: 'center', widthGrow: 0.6, minWidth: 55 },
            { title: 'Unit', field: 'UnitId', frozen: true, hozAlign: 'center', widthGrow: 0.8, minWidth: 55, html: true }
        ];
        $.each(years, (id, year) => columns.push({ title: year, field: year, widthGrow: 1, minWidth: 55, number: { nullable, validate } }));
        Object.assign(this, { casename, years, techs: genData['osy-tech'], scenarios, scenariosCount: scenarios.length, columns,
            rowClass: row => scClass[row.ScId], gridData: DataModel.RYTCMgrid(genData, data, PARAMETERS), genData,
            PARAMNAMES: DataModel.ParamName(PARAMETERS[group]), group, PARAMETERS });
    }
}
