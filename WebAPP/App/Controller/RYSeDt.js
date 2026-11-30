import { Model } from "../Model/RYSeDt.Model.js";
import { SharedParameterGrid } from "./SharedParameterGrid.js";
const config = { Model, group: 'RYSeDt', file: 'RYSeDt.json', grid: '#osy-gridRYSeDt', save: '#osy-saveRYSeDtdata', keys: ['SeId', 'DtId'], labels: ['Se', 'Dt', 'Sc'], csv: ['Sc', 'Se', 'Dt', 'UnitId'] };
export default class RYSeDt { static onLoad(group, param) { SharedParameterGrid.onLoad(this, config, group, param); } }
