import { DataModel } from "../../Classes/DataModel.Class.js";

export class Model {
    constructor(casename, genData, RYTEdata, group, PARAMETERS, param) {
        this.d = 2;
        if (!casename) return;

        const years = genData['osy-years'];
        const scenarios = genData['osy-scenarios'];
        const techs = DataModel.emissionTechs(genData['osy-tech']);
        const emissions = DataModel.activityEmis(genData);
        const scenarioClasses = Object.fromEntries(
            scenarios.map((scenario, index) => [scenario.ScenarioId, 'SC_' + index])
        );
        const nullable = row => row.ScId !== 'SC_0';
        const validate = value => value >= 0 ? null : 'Value must be positive!';

        this.casename = casename;
        this.years = years;
        this.techs = techs;
        this.techIds = DataModel.TechId(genData);
        this.emis = emissions;
        this.scenarios = scenarios;
        this.scenariosCount = scenarios.length;
        this.columns = [
            { title: 'Scenario', field: 'Sc', frozen: true, minWidth: 80, tooltipField: 'ScDesc' },
            { title: 'Technology', field: 'Tech', frozen: true, minWidth: 110, menu: true, tooltipField: 'TechDesc' },
            { title: 'Emission', field: 'Emis', frozen: true, minWidth: 90, menu: true, tooltipField: 'EmiDesc' },
            ...years.map(year => ({
                title: year, field: year, minWidth: 55,
                number: { nullable, validate }
            }))
        ];
        this.rowClass = row => scenarioClasses[row.ScId];
        this.gridData = DataModel.RYTEgrid(genData, RYTEdata);
        this.genData = genData;
        this.param = param;
        this.PARAMNAMES = DataModel.ParamName(PARAMETERS[group]);
        this.group = group;
        this.PARAMETERS = PARAMETERS;
    }
}
