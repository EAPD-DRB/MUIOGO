import { Model } from "../Model/RY.Model.js";
import { SharedParameterGrid } from "./SharedParameterGrid.js";

export default class RY {
    static onLoad(group, param) {
        SharedParameterGrid.onLoad(this, RY.config, group, param);
    }
}

RY.config = {
    group: 'RY', file: 'RY.json', Model,
    grid: '#osy-gridRY', chart: '#osy-chartRY', save: '#osy-saveRYTdata',
    keys: [], labels: ['Sc', 'Param', 'UnitId'], csv: ['Sc', 'Param', 'UnitId']
};
