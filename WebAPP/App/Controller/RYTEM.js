import { Model } from "../Model/RYTEM.Model.js";
import { SharedParameterGrid } from "./SharedParameterGrid.js";
const config = { Model, group: 'RYTEM', file: 'RYTEM.json', grid: '#osy-gridRYTEM', save: '#osy-saveRYTEMdata', keys: ['TechId', 'EmisId', 'MoId'], labels: ['Tech', 'Emis', 'MoId', 'Sc'], csv: ['Sc', 'Tech', 'Emis', 'MoId', 'UnitId'] };
export default class RYTEM { static onLoad(group, param) { SharedParameterGrid.onLoad(this, config, group, param); } }
