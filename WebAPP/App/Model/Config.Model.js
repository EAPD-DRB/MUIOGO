import { DataModel } from "../../Classes/DataModel.Class.js";
import { GROUPNAMES, PARAMORDER, UNITDEFINITION, RESULTGROUPNAMES } from "../../Classes/Const.Class.js";

export class Model {
    constructor(casename, PARAMETERS, VARIABLES, DUALS, INDICATORS) {
        this.casename = casename;
        const unitsDef = DataModel.getUnitsDef(UNITDEFINITION);
        const indicatorDef = DataModel.getIndicatorDef(VARIABLES);
        const indicatorRuleData = Object.fromEntries(
            Object.entries(indicatorDef).map(([key, value]) => [key, value.name])
        );

        const catalogueRows = (catalogue, includeFormula = false) => {
            const rows = [];
            Object.entries(catalogue).forEach(([group, entries]) => {
                entries.forEach(entry => {
                    const row = {
                        groupId: group,
                        groupName: RESULTGROUPNAMES[group] || group,
                        id: entry.id,
                        value: entry.value,
                        name: entry.name,
                        setrelation: entry.setrelation,
                        unit: jsonLogic.apply(entry.unitRule, unitsDef),
                        unitRule: entry.unitRule
                    };
                    if (includeFormula) {
                        row.formula = jsonLogic.apply(entry.formulaRule, indicatorRuleData);
                        row.formulaRule = entry.formulaRule;
                    }
                    rows.push(row);
                });
            });
            return rows;
        };

        this.gridParamData = [];
        PARAMORDER.forEach(group => {
            (PARAMETERS[group] || []).forEach(entry => {
                this.gridParamData.push({
                    groupId: group,
                    groupName: GROUPNAMES[group],
                    id: entry.id,
                    value: entry.value,
                    name: entry.name,
                    default: entry.default,
                    enable: entry.enable,
                    menu: entry.menu,
                    unit: jsonLogic.apply(entry.unitRule, unitsDef),
                    unitRule: entry.unitRule,
                    setrelation: entry.setrelation
                });
            });
        });

        this.gridVarData = catalogueRows(VARIABLES);
        this.gridDualData = catalogueRows(DUALS);
        this.gridIndicatorData = catalogueRows(INDICATORS, true);
        this.tab = 'Params';
        this.ParamCounts = this.gridParamData.length;
        this.VarCounts = this.gridVarData.length;
        this.DualCounts = this.gridDualData.length;
        this.IndicatorCounts = this.gridIndicatorData.length;
        this.dualData = DataModel.getParamData(DUALS);
        this.indicatorData = DataModel.getParamData(INDICATORS);
        this.indicatorRuleData = indicatorRuleData;
        this.indicatorDef = indicatorDef;
        this.unitsDef = unitsDef;
        this.paramById = DataModel.getParamById(PARAMETERS);
        this.GROUPNAMES = GROUPNAMES;
        this.RESULTGROUPNAMES = RESULTGROUPNAMES;
        this.paramNames = DataModel.getParamData(PARAMETERS);
        this.varNames = DataModel.getParamData(VARIABLES);
    }
}
