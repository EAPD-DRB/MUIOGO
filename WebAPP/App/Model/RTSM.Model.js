import { DataModel } from "../../Classes/DataModel.Class.js";

export class Model {
    constructor(casename, genData, data, group, PARAMETERS, param, cases) {
        this.d = 3;
        if (!casename) { this.casename = null; return; }
        const scenarios = genData['osy-scenarios'], scClass = {};
        $.each(scenarios, (id, obj) => { scClass[obj.ScenarioId] = 'SC_' + id; });
        const nullable = row => row.ScId !== 'SC_0';
        const validate = value => value >= 0 ? null : 'Value must be positive!';
        this.casename = casename;
        this.cases = cases;
        this.scenarios = scenarios;
        this.scenariosCount = scenarios.length;
        this.columns = [
            { title: 'Scenario', field: 'Sc', frozen: true, sortable: true, widthGrow: 1.2, minWidth: 70, tooltipField: 'ScDesc' },
            { title: 'Technology', field: 'Tech', frozen: true, sortable: true, menu: true, widthGrow: 1.5, minWidth: 90, tooltipField: 'TechDesc' },
            { title: 'Storage', field: 'Stg', frozen: true, sortable: true, menu: true, widthGrow: 1.4, minWidth: 85, tooltipField: 'StgDesc' },
            { title: 'MoO', field: 'MoId', frozen: true, hozAlign: 'center', widthGrow: 0.7, minWidth: 55 },
            { title: 'Unit', field: 'UnitId', frozen: true, hozAlign: 'center', widthGrow: 0.8, minWidth: 55, html: true },
            { title: 'Value', field: 'Value', widthGrow: 1.2, minWidth: 70, number: { nullable, validate } }
        ];
        this.rowClass = row => scClass[row.ScId];
        this.RTSMdata = data;
        this.gridData = DataModel.RTSMgrid(genData, data, PARAMETERS);
        this.genData = genData;
        this.param = param;
        this.PARAMNAMES = DataModel.ParamName(PARAMETERS[group]);
        this.group = group;
        this.PARAMETERS = PARAMETERS;
    }
}
