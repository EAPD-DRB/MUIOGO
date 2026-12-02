import { DataModel } from "../../Classes/DataModel.Class.js";

export class Model {
    constructor(casename, genData, data, group, PARAMETERS, param) {
        this.d = 3;
        if (!casename) return;

        const gridData = DataModel.Rgrid(genData, data, PARAMETERS);
        this.casename = casename;
        this.scenarios = genData['osy-scenarios'];
        this.scenariosCount = this.scenarios.length;
        this.valueFields = [{ field: 'value', name: '' }];
        this.valueIds = ['value'];
        this.valueNames = { value: 'Value' };
        this.valueUnits = Object.fromEntries(
            Object.entries(gridData).map(([id, rows]) => [id, { value: rows[0] ? rows[0].UnitId : '' }])
        );
        this.gridData = gridData;
        this.genData = genData;
        this.param = param;
        this.PARAMNAMES = DataModel.ParamName(PARAMETERS[group]);
        this.group = group;
        this.PARAMETERS = PARAMETERS;
    }
}
