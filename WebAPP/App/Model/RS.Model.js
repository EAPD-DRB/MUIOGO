import { DataModel } from "../../Classes/DataModel.Class.js";

export class Model {
    constructor(casename, genData, data, group, PARAMETERS, param) {
        this.d = 0;
        if (!casename) return;

        const storages = genData['osy-stg'];
        const gridData = DataModel.RSgrid(genData, data, PARAMETERS);
        const units = {};
        Object.entries(gridData).forEach(([paramId, rows]) => {
            units[paramId] = {};
            storages.forEach(storage => { units[paramId][storage.StgId] = rows[0] ? rows[0][storage.StgId + '_UnitId'] : ''; });
        });
        this.casename = casename;
        this.stgs = storages;
        this.stgIds = storages.map(storage => storage.StgId);
        this.stgNames = DataModel.StgName(genData);
        this.stgUnit = units;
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
