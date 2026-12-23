import { DataModel } from "../../Classes/DataModel.Class.js";

export class Model {
    constructor(casename, genData, data, group, PARAMETERS, param) {
        this.d = 3;
        this.param = param;
        if (!casename) {
            Object.assign(this, { casename: null, years: null, columns: null, gridData: null, genData: null, PARAMNAMES: null, group, PARAMETERS });
            return;
        }

        const years = genData['osy-years'];
        const scenarios = genData['osy-scenarios'];
        const scClass = {};
        $.each(scenarios, (id, obj) => { scClass[obj.ScenarioId] = 'SC_' + id; });
        const nullable = row => row.ScId !== 'SC_0';
        // VariableCost (VC) can legitimately be negative; other RYTM parameters cannot.
        const validate = value => this.param === 'VC' || value >= 0 ? null : 'Value must be positive!';
        const columns = [
            { title: 'Scenario', field: 'Sc', frozen: true, sortable: true, widthGrow: 1.1, minWidth: 70, tooltipField: 'ScDesc' },
            { title: 'Technology', field: 'Tech', frozen: true, sortable: true, menu: true, widthGrow: 1.5, minWidth: 90, tooltipField: 'TechDesc' },
            { title: 'MoO', field: 'MoId', frozen: true, hozAlign: 'center', widthGrow: 0.7, minWidth: 55 },
            { title: 'Unit', field: 'UnitId', frozen: true, hozAlign: 'center', widthGrow: 0.9, minWidth: 60, html: true }
        ];
        $.each(years, (id, year) => columns.push({ title: year, field: year, widthGrow: 1, minWidth: 55, number: { nullable, validate } }));

        Object.assign(this, {
            casename, years, techs: genData['osy-tech'], scenarios, scenariosCount: scenarios.length,
            columns, rowClass: row => scClass[row.ScId],
            gridData: DataModel.RYTMgrid(genData, data, PARAMETERS), genData,
            PARAMNAMES: DataModel.ParamName(PARAMETERS[group]), group, PARAMETERS
        });
    }
}
