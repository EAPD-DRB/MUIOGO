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
            { title: 'Technology', field: 'Tech', frozen: true, sortable: true, menu: true, widthGrow: 1.4, minWidth: 90, tooltipField: 'TechDesc' },
            { title: 'Timeslice', field: 'Ts', frozen: true, sortable: true, menu: true, widthGrow: 1, minWidth: 70 }
        ];
        $.each(years, (id, year) => columns.push({ title: year, field: year, widthGrow: 1, minWidth: 55, number: { nullable, validate } }));
        Object.assign(this, { casename, years, techs: genData['osy-tech'], scenarios, scenariosCount: scenarios.length, columns,
            rowClass: row => scClass[row.ScId], gridData: DataModel.RYTTsgrid(genData, data), genData, param,
            PARAMNAMES: DataModel.ParamName(PARAMETERS[group]), group, PARAMETERS });
    }
}
