import { Model } from "../Model/Settings.Model.js";
import { Message } from "../../Classes/Message.Class.js";
import { Base } from "../../Classes/Base.Class.js";
export default class Settings {
    static Load(){
        let model = new Model();
        this.initPage(model);

    }

    static initPage(model) {
        this.renderUnits(model.units, model.lstgUnits || []);
        $("#ddlPivotDecimalPoints").val(model.lstgDecimalPoints || "");

        this.initEvents(model);
    }

    static renderUnits(units, selectedUnits) {
        const selectedIds = new Set(selectedUnits.map(unit => unit.id));
        const groups = new Map();
        units.forEach(unit => {
            if (!groups.has(unit.group)) groups.set(unit.group, []);
            groups.get(unit.group).push(unit);
        });

        const list = document.getElementById("dllSettingUnits");
        list.replaceChildren();
        groups.forEach((groupUnits, groupName) => {
            const section = document.createElement("fieldset");
            section.className = "osy-settings-unit-group";
            const legend = document.createElement("legend");
            legend.textContent = groupName;
            section.appendChild(legend);
            groupUnits.forEach(unit => {
                const label = document.createElement("label");
                label.className = "osy-settings-unit-option";
                label.dataset.search = `${unit.id} ${unit.name} ${unit.group}`.toLowerCase();
                const checkbox = document.createElement("input");
                checkbox.type = "checkbox";
                checkbox.className = "osy-setting-unit";
                checkbox.value = unit.id;
                checkbox.checked = selectedIds.has(unit.id);
                const name = document.createElement("span");
                name.innerHTML = unit.name;
                label.append(checkbox, name);
                section.appendChild(label);
            });
            list.appendChild(section);
        });

        $("#dllSettingUnitsFilter").off("input").on("input", function () {
            const query = this.value.trim().toLowerCase();
            $(".osy-settings-unit-option").each(function () {
                this.hidden = query !== "" && !this.dataset.search.includes(query);
            });
            $(".osy-settings-unit-group").each(function () {
                this.hidden = !$(this).find(".osy-settings-unit-option:not([hidden])").length;
            });
        });
    }

    static initEvents(model){

        $("#demo-setting").off('click');
        $("#demo-setting").on('click', function () {
            $(".demo").toggleClass("activate");
            $("#demo-setting i").toggleClass("fa-spin");
        });

        $("#osy-saveSettings").off('click');
        $("#osy-saveSettings").on('click', function () {

            const checkedIds = new Set($("#dllSettingUnits .osy-setting-unit:checked").map(function () {
                return this.value;
            }).get());
            const UnitsSettings = model.units
                .filter(unit => checkedIds.has(unit.id))
                .map(unit => ({id: unit.id, name: unit.name, group: unit.group}));
            if (UnitsSettings.length > 0) {
                localStorage.setItem("osy-units", JSON.stringify(UnitsSettings));
            }
            else{
                localStorage.removeItem("osy-units");
            }

            const pivotDecimalPoints = $("#ddlPivotDecimalPoints").val();
            if(pivotDecimalPoints){
                localStorage.setItem("osy-decimalpoints", pivotDecimalPoints);
            }   
            else{
                localStorage.removeItem("osy-decimalpoints");
            }

            let pageId = localStorage.getItem("osy-pageId");

            if(pageId !='Pivot' && pageId !='AddCase'){
                import(`./${pageId}.js`)
                .then((module) => {
                    const promise = [];
                    const session = Base.getSession();
                    promise.push(session);
                    promise.push(module);
                    return Promise.all(promise);

                })
                .then((data) =>{
                    let [session, module] = data; 
                    const AddCase = module.default;
                    const casename = session['session'];
                    // Call the onLoad method
                    AddCase.refreshPage(casename);
                })
                .catch((error) => {
                    console.error('Error importing module:', error);
                }); 
            }else if(pageId =='AddCase'){
                            Message.loaderStart();
            location.reload();
            }
            else{
                import(`../../AppResults/Controller/${pageId}.js`)
                .then((module) => {
                    const promise = [];
                    const session = Base.getSession();
                    promise.push(session);
                    promise.push(module);
                    return Promise.all(promise);

                })
                .then((data) =>{
                    let [session, module] = data; 
                    const Page = module.default;
                    const casename = session['session'];
                    // Call the onLoad method
                    Page.refreshPage(casename);
                })
                .catch((error) => {
                    console.error('Error importing module:', error);
                });  
            }

            Message.smallBoxInfo("Info!", "MUIO settings have been saved successfully!", 5000);
            $(".demo").toggleClass("activate");

        });

        $("#osy-resetSettings").off('click');
        $("#osy-resetSettings").on('click', function () {
            localStorage.clear();
            $("#dllSettingUnits .osy-setting-unit").prop("checked", false);
            $("#dllSettingUnitsFilter").val("").trigger("input");
            $("#ddlPivotDecimalPoints").val("");
            Message.smallBoxInfo("Info!", "You have reset MUIO settings!", 5000);
            $(".demo").toggleClass("activate");

        });

        $("#osy-sounds").off('click');
        $("#osy-sounds").on('click', function (e) {
            e.preventDefault();
            e.stopImmediatePropagation();

			$.sound_on = !$.sound_on;
            if( $.sound_on ==false){
                $(this).find($(".fa")).removeClass('fa-volume-up').addClass('fa-volume-off');
                $.smallBox({
                    title : "MUTE",
                    content : "All sounds have been muted!",
                    color : "#a90329",
                    timeout: 4000,
                    icon : "fa fa-volume-off"
                });
            }else{
                $(this).find($(".fa")).removeClass('fa-volume-off').addClass('fa-volume-up');
                $.smallBox({
                    title : "UNMUTE",
                    content : "All sounds have been turned on!",
                    color : "#40ac2b",
                    sound_file: 'voice_alert',
                    timeout: 5000,
                    icon : "fa fa-volume-up"
                });
            }
			
        });
    }
}
