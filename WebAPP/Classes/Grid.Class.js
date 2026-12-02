// Tabulator grid factories for CLEWS structure editors.
import { UNITS, TAGS, STORAGE_OPERATIONS, BALANCE_LEVELS } from './Const.Class.js';
import { Message } from "./Message.Class.js";
import { DataGrid } from "./DataGrid.Class.js";

export class Grid {
    // Seasons: the name is fixed and only the description is editable.
    static seGrid(rows, {onChange = null} = {}) {
        if (this.seGridInstance) this.seGridInstance.destroy();
        this.seGridInstance = new DataGrid('#osy-gridSe', {
            rows: rows,
            key: row => row.SeId,
            rangeSelection: false,
            layout: 'fitColumns',
            height: 'auto',
            columns: [
                { title: 'Season name', field: 'Se', widthGrow: 10, minWidth: 110 },
                { title: 'Description', field: 'Desc', widthGrow: 90, minWidth: 200, text: {} }
            ],
            onChange: onChange,
            onInvalid: message => Message.smallBoxWarning('Input message', message, 3000)
        });
        return this.seGridInstance;
    }

    // Day types: the name is fixed and only the description is editable.
    static dtGrid(rows, {onChange = null} = {}) {
        if (this.dtGridInstance) this.dtGridInstance.destroy();
        this.dtGridInstance = new DataGrid('#osy-gridDt', {
            rows: rows,
            key: row => row.DtId,
            rangeSelection: false,
            layout: 'fitColumns',
            height: 'auto',
            columns: [
                { title: 'Day type name', field: 'Dt', widthGrow: 10, minWidth: 110 },
                { title: 'Description', field: 'Desc', widthGrow: 90, minWidth: 200, text: {} }
            ],
            onChange: onChange,
            onInvalid: message => Message.smallBoxWarning('Input message', message, 3000)
        });
        return this.dtGridInstance;
    }

    // Daily time brackets: the name is fixed and only the description is editable.
    static dtbGrid(rows, {onChange = null} = {}) {
        if (this.dtbGridInstance) this.dtbGridInstance.destroy();
        this.dtbGridInstance = new DataGrid('#osy-gridDtb', {
            rows: rows,
            key: row => row.DtbId,
            rangeSelection: false,
            layout: 'fitColumns',
            height: 'auto',
            columns: [
                { title: 'Daily time bracket name', field: 'Dtb', widthGrow: 10, minWidth: 110 },
                { title: 'Description', field: 'Desc', widthGrow: 90, minWidth: 200, text: {} }
            ],
            onChange: onChange,
            onInvalid: message => Message.smallBoxWarning('Input message', message, 3000)
        });
        return this.dtbGridInstance;
    }

    // Time slices on the shared grid: the season, day type and bracket columns show names and store IDs.
    static tsGrid(timeslices, seasons, daytypes, dailytimebrackets, seNames, dtNames, dtbNames, {onChange = null, onAdd = null, onDelete = null} = {}) {
        let uniqueName = (value, slice) => timeslices.some(other => other !== slice && String(other.Ts).trim() == value)
            ? 'Year split name should be unique!' : null;
        // Options are read when an editor opens, so seasons added meanwhile are offered.
        let choices = (items, idField, nameField) => () => items.map(item => ({ value: item[idField], text: item[nameField], title: item.Desc }));
        let label = names => id => names[id] || id || '';

        if (this.tsGridInstance) this.tsGridInstance.destroy();
        this.tsGridInstance = new DataGrid('#osy-gridTs', {
            rows: timeslices,
            key: slice => slice.TsId,
            rangeSelection: false,
            layout: 'fitColumns',
            columns: [
                { title: 'Year split name', field: 'Ts', sortable: true, menu: true, widthGrow: 15, minWidth: 110, text: { validate: uniqueName } },
                { title: 'Description', field: 'Desc', widthGrow: 35, minWidth: 150, text: {} },
                { title: 'Season', field: 'SE', hozAlign: 'center', widthGrow: 13, minWidth: 90, select: { options: choices(seasons, 'SeId', 'Se'), label: label(seNames) } },
                { title: 'Day type', field: 'DT', hozAlign: 'center', widthGrow: 13, minWidth: 90, select: { options: choices(daytypes, 'DtId', 'Dt'), label: label(dtNames) } },
                { title: 'Daily time bracket', field: 'DTB', hozAlign: 'center', widthGrow: 14, minWidth: 110, select: { options: choices(dailytimebrackets, 'DtbId', 'Dtb'), label: label(dtbNames) } },
                {
                    titleHtml: '<span id="osy-addTs" class="btn btn-white btn-osy btn-xs"><i class="fa fa-plus"></i> Add year split</span>',
                    headerClick: event => {
                        if (onAdd && event.target.closest('#osy-addTs')) onAdd();
                    },
                    widthGrow: 10,
                    minWidth: 95,
                    action: {
                        html: '<span class="osy-datagrid-action deleteTs"><i class="fa fa-times danger"></i> Delete</span>',
                        visible: slice => timeslices.indexOf(slice) !== 0,
                        onClick: slice => {
                            if (onDelete) onDelete(slice);
                        }
                    }
                }
            ],
            onChange: onChange,
            onInvalid: message => Message.smallBoxWarning('Input message', message, 3000)
        });
        return this.tsGridInstance;
    }

    static techsGrid(techs, commodities, techGroups, emissions, commNames, emiNames, techGroupNames, {onChange = null, onAdd = null, onDelete = null} = {}) {
        ///settings units
        let UnitsArray = [];
        let UnitsSettings = JSON.parse(localStorage.getItem("osy-units"));
        if(UnitsSettings){
            UnitsArray = UnitsSettings
        }
        else{
            UnitsArray = UNITS;
        }

        let unitNames = {};
        $.each(UnitsArray, function (id, unit) {
            if (!(unit.id in unitNames)) unitNames[unit.id] = unit.name;
        });
        let units = {
            options: () => UnitsArray.map(unit => ({ value: unit.id, text: unit.name, group: unit.group })),
            label: id => unitNames[id] || id || ''
        };
        // Options are read when an editor opens, so items added in other tabs are offered.
        let choices = (items, idField, nameField) => () => items.map(item => ({ value: item[idField], text: item[nameField], title: item.Desc }));
        let labels = names => ids => (Array.isArray(ids) ? ids : []).map(id => names[id] || id).join(',');
        let comms = { options: choices(commodities, 'CommId', 'Comm'), label: labels(commNames) };

        // Unique among the other technologies, compared by row rather than by display position.
        let uniqueName = (value, tech) => techs.some(other => other !== tech && String(other.Tech).trim() == value)
            ? 'Technology name should be unique!' : null;

        if (this.techGrid) this.techGrid.destroy();
        this.techGrid = new DataGrid('#osy-gridTech', {
            rows: techs,
            key: tech => tech.TechId,
            rangeSelection: false,
            // Columns share the available width so the grid fits any window.
            layout: 'fitColumns',
            columns: [
                { title: 'Technology', field: 'Tech', sortable: true, menu: true, widthGrow: 8, minWidth: 95, text: { validate: uniqueName } },
                { title: 'Description', field: 'Desc', widthGrow: 15, minWidth: 110, text: {} },
                { title: 'Technology group', field: 'TG', hozAlign: 'center', widthGrow: 7, minWidth: 80, multi: { options: choices(techGroups, 'TechGroupId', 'TechGroup'), label: labels(techGroupNames) } },
                { title: 'Unit of capacity', field: 'CapUnitId', hozAlign: 'center', widthGrow: 7, minWidth: 70, select: units },
                { title: 'Unit of activity', field: 'ActUnitId', hozAlign: 'center', widthGrow: 7, minWidth: 70, select: units },
                { title: 'Input Activity Ratio', field: 'IAR', hozAlign: 'center', widthGrow: 10, minWidth: 85, multi: comms },
                { title: 'Output Activity Ratio', field: 'OAR', hozAlign: 'center', widthGrow: 10, minWidth: 85, multi: comms },
                { title: 'Input To New Capacity Ratio', field: 'INCR', hozAlign: 'center', widthGrow: 9, minWidth: 85, multi: comms },
                { title: 'Input To Total Capacity Ratio', field: 'ITCR', hozAlign: 'center', widthGrow: 9, minWidth: 85, multi: comms },
                { title: 'Emission Activity Ratio', field: 'EAR', hozAlign: 'center', widthGrow: 9, minWidth: 85, multi: { options: choices(emissions, 'EmisId', 'Emis'), label: labels(emiNames) } },
                {
                    titleHtml: '<span id="osy-addTech" class="btn btn-white btn-osy btn-xs"><i class="fa fa-plus"></i> Add technology</span>',
                    headerClick: event => {
                        if (onAdd && event.target.closest('#osy-addTech')) onAdd();
                    },
                    widthGrow: 9,
                    minWidth: 85,
                    action: {
                        html: '<span class="osy-datagrid-action deleteTech"><i class="fa fa-times danger"></i> Delete</span>',
                        onClick: tech => {
                            if (onDelete) onDelete(tech);
                        }
                    }
                }
            ],
            onChange: onChange,
            onInvalid: message => Message.smallBoxWarning('Input message', message, 3000)
        });
        return this.techGrid;
    }

    // Technology groups on the shared grid: the first group is the model default and cannot be deleted.
    static techGroupGrid(groups, {onChange = null, onAdd = null, onDelete = null} = {}) {
        let uniqueName = (value, group) => groups.some(other => other !== group && String(other.TechGroup).trim() == value)
            ? 'Technology group name should be unique!' : null;

        if (this.techGroupGridInstance) this.techGroupGridInstance.destroy();
        this.techGroupGridInstance = new DataGrid('#osy-gridTechGroup', {
            rows: groups,
            key: group => group.TechGroupId,
            rangeSelection: false,
            layout: 'fitColumns',
            height: 'auto',
            columns: [
                { title: 'Technology group name', field: 'TechGroup', sortable: true, menu: true, widthGrow: 20, minWidth: 140, text: { validate: uniqueName } },
                { title: 'Description', field: 'Desc', widthGrow: 70, minWidth: 180, text: {} },
                {
                    titleHtml: '<span id="osy-addTechGroup" class="btn btn-white btn-osy btn-xs"><i class="fa fa-plus"></i> Add group</span>',
                    headerClick: event => {
                        if (onAdd && event.target.closest('#osy-addTechGroup')) onAdd();
                    },
                    widthGrow: 10,
                    minWidth: 85,
                    action: {
                        html: '<span class="osy-datagrid-action deleteTechGroup"><i class="fa fa-times danger"></i> Delete</span>',
                        visible: group => groups.indexOf(group) !== 0,
                        onClick: group => {
                            if (onDelete) onDelete(group);
                        }
                    }
                }
            ],
            onChange: onChange,
            onInvalid: message => Message.smallBoxWarning('Input message', message, 3000)
        });
        return this.techGroupGridInstance;
    }

    // Units for the configuration grids: the Settings page may override the built-in list.
    static unitColumn() {
        let units = JSON.parse(localStorage.getItem("osy-units")) || UNITS;
        let names = {};
        $.each(units, function (id, unit) {
            if (!(unit.id in names)) names[unit.id] = unit.name;
        });
        return {
            options: () => units.map(unit => ({ value: unit.id, text: unit.name, group: unit.group })),
            label: id => names[id] || id || ''
        };
    }

    // Commodities on the shared grid; at least one must remain, so the last row keeps no Delete.
    static commGrid(commodities, {onChange = null, onAdd = null, onDelete = null} = {}) {
        let uniqueName = (value, comm) => commodities.some(other => other !== comm && String(other.Comm).trim() == value)
            ? 'Commodity name should be unique!' : null;
        let balanceNames = Object.fromEntries(BALANCE_LEVELS.map(level => [level.id, level.name]));
        let balanceLevels = {
            options: () => BALANCE_LEVELS.map(level => ({ value: level.id, text: level.name })),
            label: id => balanceNames[id] || id || ''
        };

        if (this.commGridInstance) this.commGridInstance.destroy();
        this.commGridInstance = new DataGrid('#osy-gridComm', {
            rows: commodities,
            key: comm => comm.CommId,
            rangeSelection: false,
            layout: 'fitColumns',
            columns: [
                { title: 'Commodity name', field: 'Comm', sortable: true, menu: true, widthGrow: 20, minWidth: 120, text: { validate: uniqueName } },
                { title: 'Description', field: 'Desc', widthGrow: 40, minWidth: 160, text: {} },
                { title: 'Balance Level', field: 'BalanceLevel', hozAlign: 'center', widthGrow: 15, minWidth: 100, select: balanceLevels },
                { title: 'Unit', field: 'UnitId', hozAlign: 'center', widthGrow: 15, minWidth: 90, select: this.unitColumn() },
                {
                    titleHtml: '<span id="osy-addComm" class="btn btn-white btn-osy btn-xs"><i class="fa fa-plus"></i> Add</span>',
                    headerClick: event => {
                        if (onAdd && event.target.closest('#osy-addComm')) onAdd();
                    },
                    widthGrow: 10,
                    minWidth: 85,
                    action: {
                        html: '<span class="osy-datagrid-action deleteComm"><i class="fa fa-times danger"></i> Delete</span>',
                        visible: () => commodities.length > 1,
                        onClick: comm => {
                            if (onDelete) onDelete(comm);
                        }
                    }
                }
            ],
            onChange: onChange,
            onInvalid: message => Message.smallBoxWarning('Input message', message, 3000)
        });
        return this.commGridInstance;
    }

    // Emissions on the shared grid: the first emission is the model default and cannot be deleted.
    static emisGrid(emissions, {onChange = null, onAdd = null, onDelete = null} = {}) {
        let uniqueName = (value, emis) => emissions.some(other => other !== emis && String(other.Emis).trim() == value)
            ? 'Emission name should be unique!' : null;

        if (this.emisGridInstance) this.emisGridInstance.destroy();
        this.emisGridInstance = new DataGrid('#osy-gridEmis', {
            rows: emissions,
            key: emis => emis.EmisId,
            rangeSelection: false,
            layout: 'fitColumns',
            height: 'auto',
            columns: [
                { title: 'Emission name', field: 'Emis', sortable: true, menu: true, widthGrow: 20, minWidth: 120, text: { validate: uniqueName } },
                { title: 'Description', field: 'Desc', widthGrow: 50, minWidth: 160, text: {} },
                { title: 'Unit', field: 'UnitId', hozAlign: 'center', widthGrow: 20, minWidth: 90, select: this.unitColumn() },
                {
                    titleHtml: '<span id="osy-addEmis" class="btn btn-white btn-osy btn-xs"><i class="fa fa-plus"></i> Add emission</span>',
                    headerClick: event => {
                        if (onAdd && event.target.closest('#osy-addEmis')) onAdd();
                    },
                    widthGrow: 10,
                    minWidth: 85,
                    action: {
                        html: '<span class="osy-datagrid-action deleteEmis"><i class="fa fa-times danger"></i> Delete</span>',
                        visible: emis => emissions.indexOf(emis) !== 0,
                        onClick: emis => {
                            if (onDelete) onDelete(emis);
                        }
                    }
                }
            ],
            onChange: onChange,
            onInvalid: message => Message.smallBoxWarning('Input message', message, 3000)
        });
        return this.emisGridInstance;
    }

    // Storage on the shared grid: the technology columns hold one TechId each and may be empty.
    static stgGrid(storages, techs, techNames, {onChange = null, onAdd = null, onDelete = null} = {}) {
        let uniqueName = (value, storage) => storages.some(other => other !== storage && String(other.Stg).trim() == value)
            ? 'Storage name should be unique!' : null;
        let technologies = {
            options: () => [{ value: '', text: '' }].concat(techs.map(tech => ({ value: tech.TechId, text: tech.Tech, title: tech.Desc }))),
            label: id => techNames[id] || id || ''
        };
        let operations = {
            options: () => STORAGE_OPERATIONS.map(operation => ({ value: operation, text: operation })),
            label: operation => operation || ''
        };

        if (this.stgGridInstance) this.stgGridInstance.destroy();
        this.stgGridInstance = new DataGrid('#osy-gridStg', {
            rows: storages,
            key: storage => storage.StgId,
            rangeSelection: false,
            layout: 'fitColumns',
            height: 'auto',
            columns: [
                { title: 'Storage name', field: 'Stg', sortable: true, menu: true, widthGrow: 20, minWidth: 110, text: { validate: uniqueName } },
                { title: 'Description', field: 'Desc', widthGrow: 20, minWidth: 130, text: {} },
                { title: 'Unit', field: 'UnitId', hozAlign: 'center', widthGrow: 10, minWidth: 80, select: this.unitColumn() },
                { title: 'Technology to storage', field: 'TTS', hozAlign: 'center', widthGrow: 15, minWidth: 110, select: technologies },
                { title: 'Technology from storage', field: 'TFS', hozAlign: 'center', widthGrow: 15, minWidth: 110, select: technologies },
                { title: 'Storage operations', field: 'Operation', hozAlign: 'center', widthGrow: 10, minWidth: 95, select: operations },
                {
                    titleHtml: '<span id="osy-addStg" class="btn btn-white btn-osy btn-xs"><i class="fa fa-plus"></i> Add storage</span>',
                    headerClick: event => {
                        if (onAdd && event.target.closest('#osy-addStg')) onAdd();
                    },
                    widthGrow: 10,
                    minWidth: 85,
                    action: {
                        html: '<span class="osy-datagrid-action deleteStg"><i class="fa fa-times danger"></i> Delete</span>',
                        onClick: storage => {
                            if (onDelete) onDelete(storage);
                        }
                    }
                }
            ],
            onChange: onChange,
            onInvalid: message => Message.smallBoxWarning('Input message', message, 3000)
        });
        return this.stgGridInstance;
    }

    // Scenarios on the shared grid: the base scenario is the first row and cannot be deleted.
    static scenarioGrid(scenarios, {onChange = null, onAdd = null, onDelete = null} = {}) {
        let uniqueName = (value, scenario) => scenarios.some(other => other !== scenario && String(other.Scenario).trim() == value)
            ? 'Scenario name should be unique!' : null;

        if (this.scenarioGridInstance) this.scenarioGridInstance.destroy();
        this.scenarioGridInstance = new DataGrid('#osy-gridScenario', {
            rows: scenarios,
            key: scenario => scenario.ScenarioId,
            rangeSelection: false,
            layout: 'fitColumns',
            height: 'auto',
            columns: [
                { title: 'Scenario name', field: 'Scenario', sortable: true, menu: true, widthGrow: 20, minWidth: 120, text: { validate: uniqueName } },
                { title: 'Description', field: 'Desc', widthGrow: 70, minWidth: 200, text: {} },
                {
                    titleHtml: '<span id="osy-addScenario" class="btn btn-white btn-osy btn-xs"><i class="fa fa-plus"></i> Add scenario</span>',
                    headerClick: event => {
                        if (onAdd && event.target.closest('#osy-addScenario')) onAdd();
                    },
                    widthGrow: 10,
                    minWidth: 85,
                    action: {
                        html: '<span class="osy-datagrid-action deleteScenario"><i class="fa fa-times danger"></i> Delete</span>',
                        visible: scenario => scenarios.indexOf(scenario) !== 0,
                        onClick: scenario => {
                            if (onDelete) onDelete(scenario);
                        }
                    }
                }
            ],
            onChange: onChange,
            onInvalid: message => Message.smallBoxWarning('Input message', message, 3000)
        });
        return this.scenarioGridInstance;
    }

    // Constraints on the shared grid: Tag is stored as a number and Technology holds a list of TechIds.
    static constraintGrid(techs, constraints, techNames, {onChange = null, onAdd = null, onDelete = null} = {}) {
        let uniqueName = (value, constraint) => constraints.some(other => other !== constraint && String(other.Con).trim() == value)
            ? 'Constraint name should be unique!' : null;
        let tagNames = {};
        $.each(TAGS, function (index, tag) { tagNames[tag.id] = tag.name; });
        let tags = {
            numeric: true,
            options: () => TAGS.map(tag => ({ value: tag.id, text: tag.name })),
            label: id => tagNames[id] || ''
        };
        let technologies = {
            options: () => techs.map(tech => ({ value: tech.TechId, text: tech.Tech, title: tech.Desc })),
            label: ids => (ids || []).map(id => techNames[id] || id).join(', ')
        };

        if (this.constraintGridInstance) this.constraintGridInstance.destroy();
        this.constraintGridInstance = new DataGrid('#osy-gridConstraint', {
            rows: constraints,
            key: constraint => constraint.ConId,
            rangeSelection: false,
            layout: 'fitColumns',
            height: 'auto',
            columns: [
                { title: 'Constraint name', field: 'Con', sortable: true, menu: true, widthGrow: 20, minWidth: 120, text: { validate: uniqueName } },
                { title: 'Description', field: 'Desc', widthGrow: 40, minWidth: 150, text: {} },
                { title: 'Tag', field: 'Tag', hozAlign: 'center', widthGrow: 10, minWidth: 90, select: tags },
                { title: 'Technology', field: 'CM', hozAlign: 'center', widthGrow: 20, minWidth: 110, multi: technologies },
                {
                    titleHtml: '<span id="osy-addConstraint" class="btn btn-white btn-osy btn-xs"><i class="fa fa-plus"></i> Add constraint</span>',
                    headerClick: event => {
                        if (onAdd && event.target.closest('#osy-addConstraint')) onAdd();
                    },
                    widthGrow: 10,
                    minWidth: 95,
                    action: {
                        html: '<span class="osy-datagrid-action deleteConstraint"><i class="fa fa-times danger"></i> Delete</span>',
                        onClick: constraint => {
                            if (onDelete) onDelete(constraint);
                        }
                    }
                }
            ],
            onChange: onChange,
            onInvalid: message => Message.smallBoxWarning('Input message', message, 3000)
        });
        return this.constraintGridInstance;
    }

    // Indicators on the shared grid keep the commodities column hidden.
    static indicatorGrid(techs, comms, indicators, indicatorTypes, techNames, commNames, {onChange = null, onAdd = null, onDelete = null} = {}) {
        let uniqueName = (value, indicator) => indicators.some(other => other !== indicator && String(other.Indicator).trim() == value)
            ? 'Indicator name should be unique!' : null;
        let typeNames = {};
        $.each(indicatorTypes, function (index, type) { typeNames[type.id] = type.value; });
        let names = lookup => ids => (ids || []).map(id => lookup[id] || id).join(', ');

        if (this.indicatorGridInstance) this.indicatorGridInstance.destroy();
        this.indicatorGridInstance = new DataGrid('#osy-gridIndicator', {
            rows: indicators,
            key: indicator => indicator.IndicatorId,
            rangeSelection: false,
            layout: 'fitColumns',
            height: 'auto',
            columns: [
                { title: 'Indicator name', field: 'Indicator', sortable: true, menu: true, widthGrow: 15, minWidth: 120, text: { validate: uniqueName } },
                { title: 'Description', field: 'Desc', widthGrow: 20, minWidth: 130, text: {} },
                {
                    title: 'Type', field: 'IndicatorTypeId', hozAlign: 'center', widthGrow: 20, minWidth: 110,
                    select: { options: () => indicatorTypes.map(type => ({ value: type.id, text: type.value })), label: id => typeNames[id] || id || '' }
                },
                {
                    title: 'Technologies', field: 'Techs', hozAlign: 'center', widthGrow: 35, minWidth: 130,
                    multi: { options: () => techs.map(tech => ({ value: tech.TechId, text: tech.Tech, title: tech.Desc })), label: names(techNames) }
                },
                {
                    title: 'Commodities', field: 'Comms', hozAlign: 'center', visible: false, widthGrow: 20, minWidth: 110,
                    multi: { options: () => comms.map(comm => ({ value: comm.CommId, text: comm.Comm, title: comm.Desc })), label: names(commNames) }
                },
                {
                    titleHtml: '<span id="osy-addIndicator" class="btn btn-white btn-osy btn-xs"><i class="fa fa-plus"></i> Add indicator</span>',
                    headerClick: event => {
                        if (onAdd && event.target.closest('#osy-addIndicator')) onAdd();
                    },
                    widthGrow: 10,
                    minWidth: 95,
                    action: {
                        html: '<span class="osy-datagrid-action deleteIndicator"><i class="fa fa-times danger"></i> Delete</span>',
                        onClick: indicator => {
                            if (onDelete) onDelete(indicator);
                        }
                    }
                }
            ],
            onChange: onChange,
            onInvalid: message => Message.smallBoxWarning('Input message', message, 3000)
        });
        return this.indicatorGridInstance;
    }
}
