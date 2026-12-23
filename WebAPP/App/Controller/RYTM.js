import { Model } from "../Model/RYTM.Model.js";
import { SharedParameterGrid } from "./SharedParameterGrid.js";

const config = {
    Model, group: 'RYTM', file: 'RYTM.json', grid: '#osy-gridRYTM', save: '#osy-saveRYTMdata',
    keys: ['TechId', 'MoId'], labels: ['Tech', 'MoId', 'Sc'], csv: ['Sc', 'Tech', 'MoId', 'UnitId']
};

export default class RYTM {
    static onLoad(group, param) { SharedParameterGrid.onLoad(this, config, group, param); }
}
