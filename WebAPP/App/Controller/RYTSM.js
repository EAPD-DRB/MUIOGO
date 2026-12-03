import { Model } from "../Model/RYTSM.Model.js";
import { SharedParameterGrid } from "./SharedParameterGrid.js";

export default class RYTSM {
    static onLoad(group, param) {
        SharedParameterGrid.onLoad(this, RYTSM.config, group, param);
    }
}

RYTSM.config = {
    group: 'RYTSM', file: 'RYTSM.json', Model,
    grid: '#osy-gridRYTSM', save: '#osy-saveRYTSMdata', requireRows: true,
    keys: ['TechId', 'StgId', 'MoId'], labels: ['Sc', 'Tech', 'Stg', 'MoId', 'UnitId'],
    csv: ['Sc', 'Tech', 'Stg', 'MoId', 'UnitId']
};
