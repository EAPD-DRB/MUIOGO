import { DataModel } from "../../Classes/DataModel.Class.js";

export class Model {
    constructor(casename, genData, data, group, PARAMETERS, param) {
        this.d = 3;
        if (!casename) return;

        const emissions = genData['osy-emis'];
        const gridData = DataModel.REgrid(genData, data, PARAMETERS);
        const units = {};
        Object.entries(gridData).forEach(([paramId, rows]) => {
            units[paramId] = {};
            emissions.forEach(emission => { units[paramId][emission.EmisId] = rows[0] ? rows[0][emission.EmisId + '_UnitId'] : ''; });
        });
        this.casename = casename;
        this.emis = emissions;
        this.emiIds = emissions.map(emission => emission.EmisId);
        this.emiNames = DataModel.EmiName(genData);
        this.emiUnit = units;
        this.scenarios = genData['osy-scenarios'];
        this.scenariosCount = this.scenarios.length;
        this.gridData = gridData;
        this.genData = genData;
        this.param = param;
        this.PARAMNAMES = DataModel.ParamName(PARAMETERS[group]);
        this.group = group;
        this.PARAMETERS = PARAMETERS;
    }
}
