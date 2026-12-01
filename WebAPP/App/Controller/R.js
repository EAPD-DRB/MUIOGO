import { Model } from "../Model/R.Model.js";
import { DynamicParameterGrid } from "./DynamicParameterGrid.js";

export default class R {
    static onLoad(group, param) {
        DynamicParameterGrid.onLoad(this, R.config, group, param);
    }
}

R.config = {
    group: 'R', file: 'R.json', Model,
    grid: '#osy-gridR', chart: '#osy-chartR', save: '#osy-saveRYTdata',
    entities: 'valueFields', ids: 'valueIds', names: 'valueNames', units: 'valueUnits',
    id: 'field', name: 'name', decimals: () => 3, showUnit: true, scalar: true,
    allowNegative: () => false,
    validate: (param, value) => value < 0 ? 'Value must be positive!' : null
};
