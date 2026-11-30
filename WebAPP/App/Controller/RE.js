import { Model } from "../Model/RE.Model.js";
import { DynamicParameterGrid } from "./DynamicParameterGrid.js";

export default class RE {
    static onLoad(group, param) {
        DynamicParameterGrid.onLoad(this, RE.config, group, param);
    }
}

RE.config = {
    group: 'RE', file: 'RE.json', Model,
    grid: '#osy-gridRE', chart: '#osy-chartRE', save: '#osy-saveRYTdata',
    entities: 'emis', ids: 'emiIds', names: 'emiNames', units: 'emiUnit',
    id: 'EmisId', name: 'Emis', decimals: () => 3,
    allowNegative: () => true,
    // The old RE grid defined a non-negative validator but did not attach it to its columns.
    validate: () => null
};
