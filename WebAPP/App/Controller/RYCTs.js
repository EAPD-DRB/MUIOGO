import { Model } from "../Model/RYCTs.Model.js";
import { SharedParameterGrid } from "./SharedParameterGrid.js";
const config = { Model, group: 'RYCTs', file: 'RYCTs.json', grid: '#osy-gridRYCTs', save: '#osy-saveRYCTsdata', keys: ['CommId', 'TsId'], labels: ['Comm', 'Ts', 'Sc'], csv: ['Sc', 'Comm', 'Ts', 'UnitId'] };
export default class RYCTs { static onLoad(group, param) { SharedParameterGrid.onLoad(this, config, group, param); } }
