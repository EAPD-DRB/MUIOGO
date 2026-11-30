import { Model } from "../Model/RS.Model.js";
import { DynamicParameterGrid } from "./DynamicParameterGrid.js";

export default class RS {
    static onLoad(group, param) {
        DynamicParameterGrid.onLoad(this, RS.config, group, param);
    }
}

RS.config = {
    group: 'RS', file: 'RS.json', Model,
    grid: '#osy-gridRS', chart: '#osy-chartRS', save: '#osy-saveRSdata',
    entities: 'stgs', ids: 'stgIds', names: 'stgNames', units: 'stgUnit',
    id: 'StgId', name: 'Stg', decimals: () => 0,
    allowNegative: param => ['TMPAL', 'TMPAU'].includes(param),
    validate: (param, value) => {
        if (!Number.isInteger(value)) return 'Value must be a whole number!';
        if (!['TMPAL', 'TMPAU'].includes(param) && value < 0) return 'Value must be positive!';
        return null;
    }
};
