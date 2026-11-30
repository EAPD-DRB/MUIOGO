import { Model } from "../Model/RYTCn.Model.js";
import { SharedParameterGrid } from "./SharedParameterGrid.js";
const config = { Model, group: 'RYTCn', file: 'RYTCn.json', grid: '#osy-gridRYTCn', save: '#osy-saveRYTCndata', keys: ['TechId', 'ConId'], labels: ['Tech', 'Con', 'Sc'], csv: ['Sc', 'Tech', 'Con', 'UnitId'] };
export default class RYTCn { static onLoad(group, param) { SharedParameterGrid.onLoad(this, config, group, param); } }
