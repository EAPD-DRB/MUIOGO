import { escapeHtml as esc } from "../../Classes/Html.Class.js";

// What the link page offers and says, as plain functions of what the server found, so
// they can be tested without a browser.

export const linkedCases = choices => (choices.cases || []).filter(c => c.linked);
export const openCases = choices => (choices.cases || []).filter(c => !c.linked && c.runs.length);
export const baselines = economy => ((economy && economy.runs) || []).filter(r => r.kind == 'baseline');

const picked = (items, wanted, key) => items.find(i => i[key] == wanted) || items[0] || null;

// The first sentence is enough in a list; the rest is in the case.
export function runText(run){
    let about = String(run.about || '').split(/(?<=[.;])\s/)[0].replace(/[.;]$/, '');
    if (!about) return run.name;
    return about.length > 90 ? about.slice(0, 88).trimEnd() + '…' : about;
}

const option = (value, text, selected) => `<option value="${esc(value)}"${selected ? ' selected' : ''}>${esc(text)}</option>`;

function select(name, label, options, wanted, hint){
    return `<div class="ogc-formrow">${label ? `<label for="ogl_${name}">${esc(label)}</label>` : ''}
        <select class="ogc-select ogl-field" id="ogl_${name}" data-field="${name}"${label ? '' : ' aria-label="Who pays"'}>${options.map(([v, t]) => option(v, t, v == wanted)).join('')}</select>
        ${hint ? `<div class="ogl-hint">${hint}</div>` : ''}</div>`;
}

const check = (name, label, on) => `<label class="ogl-check"><input type="checkbox" class="ogl-field" data-field="${name}"${on ? ' checked' : ''}> ${esc(label)}</label>`;
const missing = text => `<div class="ogc-checknote ogc-checknote-warn">${text}</div>`;
const button = (act, icon, text, main, off) =>
    `<button class="btn ogc-btn${main ? ' ogl-btn-main' : ''}" data-act="${act}"${off ? ' disabled' : ''}><i class="fa fa-${icon}"></i> ${esc(text)}</button>`;

// ── connect two models ───────────────────────────────────────────────────────
export function connectChoice(choices, form){
    let cases = openCases(choices), economies = choices.economies || [];
    let kase = picked(cases, form.case, 'name');
    let runs = kase ? kase.runs.filter(r => !r.answer) : [];
    let base = runs.length ? (picked(runs, form.base, 'name') || {}).name : '';
    let economy = picked(economies, form.country, 'country');
    let baseline = picked(baselines(economy), form.og_baseline, 'folder');
    return {
        case: kase ? kase.name : '', base, runs,
        country: economy ? economy.country : '',
        og_baseline: baseline ? baseline.folder : '',
        policies: runs.filter(r => r.name != base),
        copy_name: kase ? kase.copy_name || '' : '',
        cases, economies, economy
    };
}

export function connectForm(choices, form, busy){
    let now = connectChoice(choices, form);
    if (!now.cases.length) return missing('No CLEWS case with a solved run is waiting to be connected. Import one on the CLEWS pages and solve its base run.');
    if (!now.economies.length) return missing('No economy model is installed. Install one on the OG-Core page.');
    let solved = baselines(now.economy);
    return select('case', 'Energy, land and water (CLEWS case)', now.cases.map(c => [c.name, c.name]), now.case)
        + select('base', 'Its run without a new policy', now.runs.map(r => [r.name, r.name]), now.base)
        + select('country', 'Economy (OG-Core country)', now.economies.map(e => [e.country, e.name]), now.country)
        + (solved.length
            ? select('og_baseline', 'Its solved baseline', solved.map(r => [r.folder, r.name]), now.og_baseline)
            : missing('This economy has no solved baseline with several industries yet. On the OG-Core pages, create a baseline with several industries and run its transition path.'))
        + (now.policies.length ? `<fieldset class="ogl-policies"><legend>Plans to bring along</legend>${now.policies.map(r => check('leave:' + r.name, runText(r), !form['leave:' + r.name])).join('')}
            <div class="ogl-hint">Each is solved again, so fewer is faster. You can make new ones later.</div></fieldset>` : '')
        + `<div class="ogc-formrow"><label for="ogl_copy">Name of the connected copy</label>
            <input type="text" id="ogl_copy" class="ogl-field" data-field="copy" maxlength="80" value="${esc(form.copy || now.copy_name)}"></div>`
        + `<div class="ogl-actions">${button('check', 'stethoscope', 'Check', false, busy)}${button('connect', 'link', 'Connect', true, busy || !solved.length)}</div>
           <div class="ogl-hint">Check takes less than a minute and changes nothing. Connect makes a copy of the case that fits this economy; the original stays as it is.</div>`;
}

// ── run a scenario ───────────────────────────────────────────────────────────
export function scenarioChoice(choices, form){
    let kase = picked(linkedCases(choices), form.case, 'name');
    let runs = kase ? kase.runs.filter(r => !r.answer && r.name != kase.base) : [];
    let reforms = [];
    (choices.economies || []).forEach(e => e.runs.forEach(r => {
        if (kase && r.kind == 'reform' && r.baseline == kase.og_baseline) reforms.push(r);
    }));
    let from = kase && (kase.scenarios || []).includes(form.from) ? form.from : '';
    let keep = from ? 'as' : 'none';
    let plan = from ? 'as' : (runs[0] || {name: 'none'}).name;      // a new scenario most often tries a plan
    return {
        case: kase ? kase.name : '', kase, runs, reforms, from,
        clews: runs.some(r => r.name == form.clews) || form.clews == 'none' ? form.clews : plan,
        og: reforms.some(r => r.folder == form.og) || form.og == 'none' ? form.og : keep
    };
}

export function suggestedName(now){
    let run = now.runs.find(r => r.name == now.clews), reform = now.reforms.find(r => r.folder == now.og);
    let parts = [run && runText(run).split(/[:,(]/)[0].trim(), reform && (reform.name.startsWith('The country') ? 'tax reform' : reform.name.replace(/ \(.*\)$/, ''))].filter(Boolean);
    if (!parts.length) return now.from ? now.from + ', again' : '';
    let text = (now.from ? [now.from] : []).concat(parts).join(' and ');
    return (text.charAt(0).toUpperCase() + text.slice(1)).slice(0, 80);
}

// The linker keeps each scenario in a folder named so (Scenario.slug), for all connected cases together.
const folderName = name => name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');

// Whether the scenario as it stands can run, and if its name is in use.
export function scenarioState(choices, form){
    let now = scenarioChoice(choices, form);
    let name = form.named ? form.name : suggestedName(now);
    let taken = !!now.kase && [...(now.kase.scenarios || []).map(folderName), ...(choices.taken || [])].includes(folderName(name));
    let empty = !now.from && now.clews == 'none' && now.og == 'none';
    return { now, name, taken, empty, off: empty || !folderName(name) || (taken && !form.replace) };
}

// Who pays in an earlier scenario, in words.
export function paysText(pays){
    let parts = money => typeof money == 'string' ? money : Object.entries(money || {}).map(([k, v]) => `${v}% ${k}`).join(', ');
    let out = Object.entries((pays && pays.budget_pays) || {}).map(([k, v]) => `the budget pays ${v}% of the extra cost of ${k}`);
    if (out.length && pays.budget_money) out.push(`found in ${parts(pays.budget_money)}`);
    if (!out.length) out.push('customers pay');
    if (pays && pays.carbon_money) out.push(`carbon money goes to ${parts(pays.carbon_money)}`);
    if (pays && (pays.incentives || []).length) out.push('with investment incentives');
    return out.join('; ');
}

function whoPays(choices, form, now){
    let money = [['', 'Choose…']].concat((choices.money || []).map(m => [m, m]));
    let before = now.from ? paysText((now.kase.who_pays || {})[now.from]) : '';
    let fields = `<div class="ogl-hint">Without a choice here, customers pay the plan’s extra cost in their prices.</div>
            <div class="ogl-line">The budget pays <input class="ogl-field ogl-percent" data-field="budget_percent" type="number" min="0" max="100" aria-label="Percent the budget pays" value="${esc(form.budget_percent || '')}"> % of the extra cost of
                <select class="ogc-select ogl-field" data-field="budget_pays_for" aria-label="What the budget pays for">${(choices.pays_for || []).map(p => option(p, p, p == form.budget_pays_for)).join('')}</select></div>
            ${select('budget_money', 'The budget finds that money in', money, form.budget_money || '')}
            ${select('carbon_money', 'Money from a carbon price goes to', money, form.carbon_money || '')}`;
    return `<details class="ogl-more"${form.more ? ' open' : ''}><summary>Who pays</summary>
            ${now.from ? select('pays', '', [['as', `As in “${now.from}”: ${before}`], ['new', 'Choose again']], form.pays || 'as') : ''}
            ${now.from && form.pays != 'new' ? '' : fields}</details>`;
}

export function scenarioForm(choices, form, busy){
    let { now, name, taken, empty, off } = scenarioState(choices, form);
    let copies = (choices.cases || []).filter(c => c.copy_of).map(c => `“${esc(c.name)}” is a copy of “${esc(c.copy_of)}” and cannot run here. Add new plans to “${esc(c.copy_of)}” itself.`);
    if (!now.kase) return missing(copies.join(' ') || 'No models are connected yet. Connect a CLEWS case and an economy first.');
    let as = now.from ? [['as', `As in “${now.from}”`]] : [];
    return select('case', 'Connected models', linkedCases(choices).map(c => [c.name, c.country ? `${c.country}: ${c.name}` : c.name]), now.case, copies.join(' '))
        + ((now.kase.scenarios || []).length ? select('from', 'Start from', [['', 'A new scenario']].concat(now.kase.scenarios.map(s => [s, s])), now.from) : '')
        + select('clews', 'Plan for energy, land and water', as.concat([['none', 'No change']], now.runs.map(r => [r.name, runText(r)])), now.clews,
            now.runs.length ? '' : 'To add one, open the connected case on the CLEWS pages, make a policy scenario and solve it.')
        + select('og', 'Economic reform', as.concat([['none', 'No change']], now.reforms.map(r => [r.folder, r.name])), now.og,
            now.reforms.length ? '' : 'To add one, make a reform of this economy’s baseline on the OG-Core pages and run it.')
        + whoPays(choices, form, now)
        + `<div class="ogc-formrow"><label for="ogl_name">Name of the scenario</label>
            <input type="text" id="ogl_name" class="ogl-field" data-field="name" maxlength="80" value="${esc(name)}"></div>`
        + `<div id="oglTaken"${taken ? '' : ' style="display:none"'}>${check('replace', 'Replace the results that have this name', form.replace)}</div>`
        + check('each_channel', 'Also show what each connection adds (takes longer)', form.each_channel)
        + `<div class="ogl-actions">${button('preview', 'eye', 'Preview', false, busy || empty)}${button('run', 'play', 'Run', true, busy || off)}</div>
           <div class="ogl-hint">Preview says what will change in each model. A run repeats both models until they agree. You can leave this page; it goes on.</div>`;
}

// What the server needs, from what is chosen. "As in" sends nothing: the scenario it starts from has it.
export function scenarioOptions(choices, form){
    let { now, name, taken } = scenarioState(choices, form);
    let out = { name, case: now.case };
    if (now.from) out.from = now.from;
    if (now.clews != 'as') out.clews = now.clews;
    if (now.og != 'as') out.og = now.og;
    let asBefore = now.from && form.pays != 'new';
    if (now.from && !asBefore) out.pays = 'new';
    if (!asBefore && Number(form.budget_percent) > 0){
        out.budget_percent = Number(form.budget_percent);
        out.budget_pays_for = form.budget_pays_for || (choices.pays_for || [])[0];
    }
    if (!asBefore) ['budget_money', 'carbon_money'].forEach(k => { if (form[k]) out[k] = form[k]; });
    if (form.each_channel) out.each_channel = true;
    if (form.replace && taken) out.replace = true;
    return out;
}

export function connectOptions(choices, form){
    let now = connectChoice(choices, form);
    return {
        case: now.case, base: now.base, country: now.country, og_baseline: now.og_baseline, name: form.copy || now.copy_name,
        policies: now.policies.map(r => r.name).filter(r => !form['leave:' + r])
    };
}

// ── what runs now, or ran last ───────────────────────────────────────────────
// With spaces that never break, so a number stays with its unit.
export function clock(seconds){
    let minutes = Math.floor(seconds / 60);
    let text = seconds < 60 ? `${Math.round(seconds)} s`
        : minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
    return text.replaceAll(' ', '\u00a0');
}

export function jobLine(job){
    if (!job || job.state == 'none') return '';
    let title = job.title ? job.title.charAt(0).toUpperCase() + job.title.slice(1) : 'The link';
    let [icon, tone, after] = {
        running: ['cog fa-spin', 'run', clock(job.seconds)],
        done: ['check', 'ok', `done in ${clock(job.seconds)}`],
        failed: ['exclamation-triangle', 'bad', 'did not finish'],
        stopped: ['stop', 'off', 'was stopped. If CLEWS was solving, it first finishes that solve']
    }[job.state];
    return `<div class="ogl-job ogl-job-${tone}"><i class="fa fa-${icon}"></i> <span>${esc(title)}: ${esc(after)}</span>
        ${job.state == 'running' ? '<button class="btn ogc-btn ogc-btn-sm" data-act="stop">Stop</button>' : '<button class="btn ogc-btn ogc-btn-sm" data-act="show-job">Show</button>'}</div>`;
}

// Notes for whoever maintains the models; they say nothing about the user's question.
const TECHNICAL = /^\s*\[|UN API token|UN WPP API|og-token|free token|save the token|Dask|distributed|Warning:|warnings\.warn/;

export function plainText(text){
    return String(text || '').split('\n').filter(line => !TECHNICAL.test(line)).join('\n').replace(/\n{3,}/g, '\n\n').trim();
}

// The linker ends the line of each slow step with "...". The last one is what it does now.
export function steps(text){
    let slow = plainText(text).split('\n').filter(line => / \.\.\.$/.test(line)).map(line => line.trim().slice(0, -4));
    return ['Comparing the two models', ...slow];
}

// The connected case that a finished connection made, by the linker's own last words.
export const madeCase = job => ((job && job.command == 'connect' && job.state == 'done' && /^(.+) is ready in MUIOGO\./m.exec(job.text)) || [])[1] || '';

export function stepList(all, made, text){
    return `<ul class="ogl-steps">${all.map((step, i) => {
        let now = !made && i == all.length - 1;
        return `<li${now ? ' class="ogl-now" aria-current="step"' : ''}><i class="fa fa-${now ? 'cog fa-spin' : 'check'}"></i> ${esc(step)}</li>`;
    }).join('')}</ul>` + (!made ? '<p>The result comes here when it is ready.</p>'
        : `<p><b>${esc(made)} is ready.</b> Choose what to try, then press Run.</p>
            <details class="ogl-said"><summary>What the linker found on the way</summary><pre>${esc(plainText(text))}</pre></details>`);
}

// A page when the linker made one; else its own words. A run that failed shows everything.
export function jobView(job){
    if (!job || job.state == 'none') return {};
    if (job.page && !job.dry && job.state != 'failed') return { page: job.page };
    if (job.state == 'running') return { steps: steps(job.text) };
    if (madeCase(job)) return { steps: steps(job.text), made: madeCase(job), said: job.text };
    return { text: job.state == 'failed' ? job.text : plainText(job.text) };
}
