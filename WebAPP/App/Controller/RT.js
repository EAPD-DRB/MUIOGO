import { Model } from "../Model/RT.Model.js";
import { DynamicParameterGrid } from "./DynamicParameterGrid.js";

export default class RT {
    static onLoad(group, param) {
        DynamicParameterGrid.onLoad(this, RT.config, group, param);
    }
}

RT.config = {
    group: 'RT', file: 'RT.json', Model,
    grid: '#osy-gridRT', chart: '#osy-chartRT', save: '#osy-saveRYTdata',
    entities: 'techs', ids: 'techIds', names: 'techNames', units: 'techUnit',
    id: 'TechId', name: 'Tech', decimals: param => param === 'OL' ? 0 : 2,
    allowNegative: param => ['TMPAL', 'TMPAU'].includes(param),
    validate: (param, value) => {
        if (!['TMPAL', 'TMPAU'].includes(param) && value < 0) return 'Value must be positive!';
        if (param === 'OL' && !Number.isInteger(value)) return 'Operation life cannot be a decimal number!';
        return null;
    }
};
