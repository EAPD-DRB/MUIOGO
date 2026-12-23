import { DataModel } from "../../Classes/DataModel.Class.js";

export class Model {
    constructor(casename, genData, RYTSMdata, group, PARAMETERS, param) {
        this.d = 3;
        if (!casename) return;

        const years = genData['osy-years'];
        const scenarios = genData['osy-scenarios'];
        const scenarioClasses = Object.fromEntries(
            scenarios.map((scenario, index) => [scenario.ScenarioId, 'SC_' + index])
        );
        const nullable = row => row.ScId !== 'SC_0';
        const validate = value => value >= 0 ? null : 'Value must be positive!';

        this.casename = casename;
        this.years = years;
        this.scenarios = scenarios;
        this.scenariosCount = scenarios.length;
        this.columns = [
            { title: 'Scenario', field: 'Sc', frozen: true, minWidth: 80, tooltipField: 'ScDesc' },
            { title: 'Technology', field: 'Tech', frozen: true, minWidth: 110, menu: true, tooltipField: 'TechDesc' },
            { title: 'Storage', field: 'Stg', frozen: true, minWidth: 90, menu: true, tooltipField: 'StgDesc' },
            { title: 'MoO', field: 'MoId', frozen: true, minWidth: 55, hozAlign: 'center' },
            { title: 'Unit', field: 'UnitId', frozen: true, minWidth: 55, hozAlign: 'center', html: true },
            ...years.map(year => ({
                title: year, field: year, minWidth: 55,
                number: { nullable, validate }
            }))
        ];
        this.rowClass = row => scenarioClasses[row.ScId];
        this.gridData = DataModel.RYTSMgrid(genData, RYTSMdata, PARAMETERS);
        this.parameterData = RYTSMdata;
        this.genData = genData;
        this.param = param;
        this.PARAMNAMES = DataModel.ParamName(PARAMETERS[group]);
        this.group = group;
        this.PARAMETERS = PARAMETERS;
    }
}
