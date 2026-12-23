import { Model } from "../Model/RYTCM.Model.js";
import { SharedParameterGrid } from "./SharedParameterGrid.js";
const config = { Model, group: 'RYTCM', file: 'RYTCM.json', grid: '#osy-gridRYTCM', save: '#osy-saveRYTCMdata', keys: ['TechId', 'CommId', 'MoId'], labels: ['Tech', 'Comm', 'MoId', 'Sc'], csv: ['Sc', 'Tech', 'Comm', 'MoId', 'UnitId'] };
export default class RYTCM { static onLoad(group, param) { SharedParameterGrid.onLoad(this, config, group, param); } }
