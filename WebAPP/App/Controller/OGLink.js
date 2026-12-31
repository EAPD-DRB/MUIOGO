import { Message } from "../../Classes/Message.Class.js";
import { OGLinkApi } from "../../Classes/OGLink.Class.js";
import { escapeHtml as esc } from "../../Classes/Html.Class.js";
import * as M from "../Model/OGLink.Model.js";

const ASK_AGAIN_MS = 2000;
let visit = 0;                  // a request of an earlier visit must not touch this one

export default class OGLink {

    static onLoad(){
        visit++;
        OGLink.choices = null;
        OGLink.job = null;
        OGLink.tab = 'connect';
        OGLink.view = 'job';
        OGLink.shown = null;
        OGLink.forms = { connect: {}, scenario: {} };
        OGLink.initEvents();
        return OGLink.refresh(true);
    }

    // Asks this tab, not localStorage: that is shared with MUIOGO's other tabs.
    static isCurrent(id){
        return id == visit && !!document.getElementById('oglPage');
    }

    static refresh(first){
        let id = visit;
        return Promise.all([OGLinkApi.getChoices(), OGLinkApi.getJob()]).then(([choices, job]) => {
            if (!OGLink.isCurrent(id)) return;
            OGLink.choices = choices;
            OGLink.job = job;
            if (first && M.linkedCases(choices).length) OGLink.tab = 'scenario';
            if (first) OGLink.forms.scenario.case = M.madeCase(job) || job.case;       // go on where the last run was
            if (!choices.linker.installed){
                $('#oglLayout').hide();
                $('#oglNote').html(`<div class="ogc-checknote ogc-checknote-warn">The link cannot run on this computer: ${esc(choices.linker.reason)}.</div>`);
                return;
            }
            OGLink.render();
            if (first && job.state != 'running' && (choices.cases || []).some(c => (c.scenarios || []).length)) return OGLink.showScenarios();
            OGLink.showJob();
            if (job.state == 'running') OGLink.follow();
        }).catch(error => {
            if (OGLink.isCurrent(id)) Message.danger(esc(error));
        });
    }

    static render(){
        let busy = OGLink.job.state == 'running', form = OGLink.forms[OGLink.tab];
        $('.ogl-side [data-act="tab"]').each(function () {
            $(this).attr('aria-selected', $(this).attr('data-tab') == OGLink.tab ? 'true' : 'false');
        });
        $('#oglForm').html(OGLink.tab == 'connect'
            ? M.connectForm(OGLink.choices, form, busy) : M.scenarioForm(OGLink.choices, form, busy));
        $('#oglJob').html(M.jobLine(OGLink.job));
    }

    // ── the right side ──────────────────────────────────────────────────────
    static show(view, content){
        OGLink.view = view;
        $('.ogl-main [data-act="view"]').each(function () {
            $(this).attr('aria-selected', $(this).attr('data-view') == view ? 'true' : 'false');
        });
        let url = content.page ? OGLinkApi.pageUrl(content.page) : null;
        $('#oglFrame').toggle(!!url);
        $('#oglOpen').toggle(!!url).attr('href', url || '#');
        $('#oglText').toggle(!url && !!content.text).text(content.text || '');
        let list = content.steps ? M.stepList(content.steps, content.made, content.said) : null;
        $('#oglEmpty').toggle(!url && !content.text);
        if (!list) $('#oglEmpty').text(content.empty || 'Nothing to show yet. Check your two models, then connect them.');
        else if (list != OGLink.steps) $('#oglEmpty').html(list);   // drawn again only when it changed, or the wheel jumps
        OGLink.steps = list;
        if (url && url != OGLink.shown) $('#oglFrame').attr('src', url);
        OGLink.shown = url;
        if (!url && content.text){
            let box = document.getElementById('oglText');
            box.scrollTop = box.scrollHeight;
        }
    }

    static showJob(){
        OGLink.show('job', M.jobView(OGLink.job));
    }

    static showScenarios(){
        let id = visit;
        return OGLinkApi.getScenarios().then(answer => {
            if (!OGLink.isCurrent(id)) return;
            OGLink.shown = null;                            // it is the same address with new contents
            OGLink.show('scenarios', answer.page ? { page: answer.page } : { empty: 'No scenario was run yet.' });
        }).catch(error => { if (OGLink.isCurrent(id)) Message.danger(esc(error)); });
    }

    // ── a job ───────────────────────────────────────────────────────────────
    static start(command, options){
        let id = visit, before = OGLink.job;
        OGLink.job = { state: 'running', title: 'starting', seconds: 0 };
        OGLink.render();
        return OGLinkApi.startJob(command, options).then(job => {
            if (!OGLink.isCurrent(id)) return;
            OGLink.job = job;
            OGLink.render();
            OGLink.showJob();
            OGLink.follow();
        }).catch(error => {
            if (!OGLink.isCurrent(id)) return;
            Message.warning(esc(error));
            OGLink.job = before;                            // also when the server does not answer the next question either
            OGLink.render();
            return OGLink.refresh();
        });
    }

    static follow(){
        let id = visit;
        clearTimeout(OGLink.timer);
        OGLink.timer = setTimeout(() => OGLinkApi.getJob().then(job => {
            if (!OGLink.isCurrent(id)) return;
            let ended = job.state != 'running';
            OGLink.job = job;
            $('#oglJob').html(M.jobLine(job));
            if (OGLink.view == 'job') OGLink.showJob();
            OGLink.tellPage();
            if (!ended) return OGLink.follow();
            return OGLink.ended(job);
        }).catch(() => { if (OGLink.isCurrent(id)) OGLink.follow(); }), ASK_AGAIN_MS);
    }

    // The page of a run asks for its own news. Some browsers do not let a closed-off frame ask, so it is told as well.
    // Only MUIOGO knows of a stop: the linker had no time to write it down.
    static tellPage(){
        let job = OGLink.job;
        if (OGLink.view != 'job' || !job || !/loop\.html$/.test(job.page || '')) return;
        OGLinkApi.getProgress(job.page).then(news => {
            let frame = document.getElementById('oglFrame');
            if (!news || !frame) return;
            if (job.state == 'stopped' && !news.outcome) Object.assign(news, { outcome: 'stopped', message: 'The run was stopped.' });
            frame.contentWindow.postMessage({ oglinkLoop: news }, '*');
        });
    }

    // A finished job can bring a connected case or a scenario to choose from.
    static ended(job){
        let id = visit;
        return OGLinkApi.getChoices().then(choices => {
            if (!OGLink.isCurrent(id)) return;
            OGLink.choices = choices;
            if (job.state == 'done' && job.command == 'connect'){
                OGLink.tab = 'scenario';
                OGLink.forms.scenario = { case: M.madeCase(job) };
            }
            OGLink.render();
        }).catch(error => { if (OGLink.isCurrent(id)) Message.danger(esc(error)); });
    }

    static act(act, element){
        let forms = OGLink.forms;
        if (act == 'tab'){ OGLink.tab = $(element).attr('data-tab'); OGLink.render(); }
        if (act == 'view') return $(element).attr('data-view') == 'job' ? OGLink.showJob() : OGLink.showScenarios();
        if (act == 'show-job') OGLink.showJob();
        if (act == 'check' || act == 'connect') return OGLink.start(act == 'check' ? 'preflight' : 'connect', M.connectOptions(OGLink.choices, forms.connect));
        if (act == 'preview' || act == 'run') return OGLink.start('simulate', Object.assign(M.scenarioOptions(OGLink.choices, forms.scenario), act == 'preview' ? { dry_run: true } : {}));
        if (act == 'stop') return OGLinkApi.stopJob().then(() => OGLink.refresh()).then(() => OGLink.tellPage()).catch(error => {
            Message.warning(esc(error));
            return OGLink.refresh();                        // it can have ended by itself
        });
    }

    // A choice draws the form again, and the keyboard stays where it was.
    static changed(element){
        let form = OGLink.forms[OGLink.tab], field = $(element).attr('data-field');
        form[field] = element.type == 'checkbox' ? element.checked : element.value;
        if (field.startsWith('leave:')) form[field] = !element.checked;      // a plan comes along unless it is unticked
        if (field == 'case' || field == 'from') ['clews', 'og', 'base', 'copy', 'pays'].forEach(k => { delete form[k]; });
        if (field == 'country') delete form.og_baseline;
        if (['case', 'from', 'clews', 'og'].includes(field)) form.replace = false;       // it was ticked for another name
        OGLink.render();
        $('#oglForm .ogl-field').filter((i, e) => e.getAttribute('data-field') == field).trigger('focus');
    }

    // Typing never draws the form again: that would take away the button that the user is about to press.
    static typed(element){
        let form = OGLink.forms[OGLink.tab], field = $(element).attr('data-field'), value = element.value.trim();
        form[field] = value;
        if (field != 'name') return;
        form.named = value != '';
        form.replace = false;
        $('#oglTaken input').prop('checked', false);
        OGLink.fit();
    }

    static fit(){
        let state = M.scenarioState(OGLink.choices, OGLink.forms.scenario);
        $('#oglTaken').toggle(state.taken);
        $('#oglForm [data-act="run"]').prop('disabled', OGLink.job.state == 'running' || state.off);
    }

    static initEvents(){
        $('#oglFrame').off('.ogl').on('load.ogl', () => OGLink.tellPage());
        $('#oglPage').off('.ogl')
            .on('click.ogl', '[data-act]', function () { OGLink.act($(this).attr('data-act'), this); })
            .on('change.ogl', 'select.ogl-field, .ogl-field[type="checkbox"]', function () { OGLink.changed(this); })
            .on('input.ogl', '.ogl-field[type="text"], .ogl-field[type="number"]', function () { OGLink.typed(this); })
            .on('change.ogl', '#ogl_name', function () { if (!this.value.trim()) this.value = M.scenarioState(OGLink.choices, OGLink.forms.scenario).name; })
            .on('click.ogl', '.ogl-more summary', function () { OGLink.forms.scenario.more = !this.parentNode.open; });
    }
}
