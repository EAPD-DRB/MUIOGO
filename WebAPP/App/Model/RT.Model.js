import { DataModel } from "../../Classes/DataModel.Class.js";

export class Model {
    constructor(casename, genData, data, group, PARAMETERS, param) {
        this.d = param === 'OL' ? 0 : 2;
        if (!casename) return;

        const techs = genData['osy-tech'];
        const gridData = DataModel.RTgrid(genData, data, PARAMETERS);
        const units = {};
        Object.entries(gridData).forEach(([paramId, rows]) => {
            units[paramId] = {};
            techs.forEach(tech => { units[paramId][tech.TechId] = rows[0] ? rows[0][tech.TechId + '_UnitId'] : ''; });
        });
        this.casename = casename;
        this.techs = techs;
        this.techIds = techs.map(tech => tech.TechId);
        this.techNames = DataModel.TechName(genData);
        this.techUnit = units;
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
