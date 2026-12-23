import { DataModel } from "../../Classes/DataModel.Class.js";
import { GROUPNAMES } from "../../Classes/Const.Class.js";

export class Model {
    constructor(casename, genData, viewData, viewTEData, PARAMETERS) {
        this.d = 2;
        this.casename = casename || null;
        if (!casename) return;

        const techNames = DataModel.TechName(genData);
        const timesliceNames = DataModel.TsName(genData);
        const commodityNames = DataModel.CommName(genData);
        const emissionNames = DataModel.EmiName(genData);
        const constraintNames = DataModel.ConName(genData);
        const scenarioNames = DataModel.ScName(genData);
        const unitData = DataModel.getUnitData(genData, PARAMETERS);
        const parametersById = DataModel.getParamById(PARAMETERS);

        const unitFor = (row, entity) => jsonLogic.apply(
            parametersById[row.groupId][row.param].unitRule,
            unitData[row.groupId][row.param][entity]
        );
        const combinedUnitFor = (row, first, second) => jsonLogic.apply(
            parametersById[row.groupId][row.param].unitRule,
            { ...unitData[row.groupId][row.param][first], ...unitData[row.groupId][row.param][second] }
        );

        Object.values(viewData).forEach(byEntity => {
            Object.values(byEntity).forEach(rows => {
                rows.forEach(row => {
                    row.groupName = GROUPNAMES[row.groupId];
                    row.Sc = scenarioNames[row.ScId];
                    if (row.TsId != null) row.Ts = timesliceNames[row.TsId];

                    if (row.Tech == null && row.EmisId == null) {
                        row.TechName = techNames[row.TechId];
                        row.CommName = null;
                        row.EmisName = null;
                        row.ConName = null;
                        row.UnitId = unitFor(row, row.TechId);
                    }
                    if (row.CommId == null && row.EmisId == null && row.ConId != null) {
                        row.TechName = techNames[row.TechId];
                        row.CommName = null;
                        row.EmisName = null;
                        row.ConName = constraintNames[row.ConId];
                        row.UnitId = unitFor(row, row.TechId);
                    } else if (row.TechId == null && row.EmisId == null) {
                        row.TechName = null;
                        row.CommName = commodityNames[row.CommId];
                        row.EmisName = null;
                        row.ConName = null;
                        row.UnitId = unitFor(row, row.CommId);
                    } else if (row.TechId == null && row.CommId == null) {
                        row.TechName = null;
                        row.CommName = null;
                        row.EmisName = emissionNames[row.EmisId];
                        row.ConName = null;
                        row.UnitId = unitFor(row, row.EmisId);
                    } else if (row.EmisId == null) {
                        row.TechName = techNames[row.TechId];
                        row.CommName = commodityNames[row.CommId];
                        row.EmisName = null;
                        row.ConName = null;
                        row.UnitId = combinedUnitFor(row, row.CommId, row.TechId);
                    } else if (row.CommId == null) {
                        row.TechName = techNames[row.TechId];
                        row.CommName = null;
                        row.EmisName = emissionNames[row.EmisId];
                        row.ConName = null;
                        row.UnitId = combinedUnitFor(row, row.EmisId, row.TechId);
                    }
                });
            });
        });

        Object.entries(viewTEData).forEach(([type, byEntity]) => {
            Object.entries(byEntity).forEach(([entity, rows]) => {
                rows.forEach(row => {
                    row.groupName = GROUPNAMES[row.groupId];
                    row.Sc = scenarioNames[row.ScId];
                    if (type === 'Tech' || type === 'Emi') row.UnitId = unitFor(row, entity);
                });
            });
        });

        this.group = 'ViewData';
        this.techs = genData['osy-tech'];
        this.TechName = techNames;
        this.EmiName = emissionNames;
        this.CommName = commodityNames;
        this.comms = genData['osy-comm'];
        this.emis = genData['osy-emis'];
        this.years = genData['osy-years'];
        this.scenarios = genData['osy-scenarios'];
        this.gridData = viewData;
        this.gridRTData = viewTEData;
    }
}
