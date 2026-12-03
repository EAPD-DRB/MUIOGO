import { Model } from "../Model/RYTC.Model.js";
import { SharedParameterGrid } from "./SharedParameterGrid.js";
const config = { Model, group: 'RYTC', file: 'RYTC.json', grid: '#osy-gridRYTC', save: '#osy-saveRYTCdata', keys: ['TechId', 'CommId'], labels: ['Tech', 'Comm', 'Sc'], csv: ['Sc', 'Tech', 'Comm', 'UnitId'] };
export default class RYTC { static onLoad(group, param) { SharedParameterGrid.onLoad(this, config, group, param); } }
