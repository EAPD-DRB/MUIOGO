import { Model } from "../Model/RYTTs.Model.js";
import { SharedParameterGrid } from "./SharedParameterGrid.js";
const config = { Model, group: 'RYTTs', file: 'RYTTs.json', grid: '#osy-gridRYTTs', save: '#osy-saveRYTTsdata', keys: ['TechId', 'TsId'], labels: ['Tech', 'Ts', 'Sc'], csv: ['Sc', 'Tech', 'Ts'] };
export default class RYTTs { static onLoad(group, param) { SharedParameterGrid.onLoad(this, config, group, param); } }
