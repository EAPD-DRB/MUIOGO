import assert from 'node:assert/strict';
import {test} from 'node:test';
import * as M from '../../WebAPP/App/Model/OGLink.Model.js';

const choices = {
    linker: {installed: true}, money: ['transfers', 'borrowing'], pays_for: ['electricity in homes', 'everything'],
    cases: [
        {name: 'Open', linked: false, copy_name: 'Open_linked_2', runs: [{name: 'BASE', about: '', answer: false}, {name: 'PLAN', about: 'No coal by 2040', answer: false}]},
        {name: 'Open_linked', linked: true, base: 'BASE_L', country: 'Xyzland', og_baseline: '/b', scenarios: ['First try'], who_pays: {'First try': {budget_pays: {everything: 50}, budget_money: {transfers: 60, borrowing: 40}}},
            runs: [{name: 'BASE_L', about: ''}, {name: 'PLAN_L', about: 'No coal by 2040. More words.'}, {name: 'first-try', about: 'Final plan', answer: true}]}],
    economies: [{country: 'og-xyz', name: 'Xyzland', runs: [
        {kind: 'baseline', name: 'The country’s example', folder: '/b', baseline: '/b'},
        {kind: 'reform', name: 'Lower tax (Mine)', folder: '/r', baseline: '/b'},
        {kind: 'reform', name: 'Other', folder: '/o', baseline: '/other'}]}]
};

test('connecting takes the case, its base run, and brings the other runs along', () => {
    assert.deepEqual(M.connectOptions(choices, {}), {case: 'Open', base: 'BASE', country: 'og-xyz', og_baseline: '/b', name: 'Open_linked_2', policies: ['PLAN']});
    assert.deepEqual(M.connectOptions(choices, {'leave:PLAN': true, copy: 'Mine'}).policies, []);
    assert.equal(M.connectOptions(choices, {copy: 'Mine'}).name, 'Mine');
    assert.deepEqual(M.connectOptions(choices, {base: 'PLAN'}).policies, ['BASE']);
});

test('an economy without a solved baseline says how to make one, and cannot connect', () => {
    const none = {...choices, economies: [{country: 'og-xyz', name: 'Xyzland', runs: []}]};
    const html = M.connectForm(none, {}, false);
    assert.match(html, /no solved baseline with several industries/);
    assert.match(html, /data-act="connect" disabled/);
    assert.match(html, /data-act="check">/);
});

test('a scenario offers policies and reforms, never the base run, an answer, or a reform of another baseline', () => {
    const now = M.scenarioChoice(choices, {});
    assert.deepEqual(now.runs.map(r => r.name), ['PLAN_L']);
    assert.deepEqual(now.reforms.map(r => r.folder), ['/r']);
    assert.equal(M.runText(now.runs[0]), 'No coal by 2040');
});

test('the name follows the choices until the user types one', () => {
    assert.equal(M.scenarioOptions(choices, {}).name, 'No coal by 2040');
    assert.equal(M.scenarioOptions(choices, {og: '/r'}).name, 'No coal by 2040 and Lower tax');
    assert.equal(M.scenarioOptions(choices, {og: '/r', named: true, name: 'Mine'}).name, 'Mine');
});

test('a repeat sends only what changes', () => {
    assert.deepEqual(M.scenarioOptions(choices, {from: 'First try'}), {name: 'First try, again', case: 'Open_linked', from: 'First try'});
    assert.deepEqual(M.scenarioOptions(choices, {from: 'First try', og: 'none', named: true, name: 'x'}),
        {name: 'x', case: 'Open_linked', from: 'First try', og: 'none'});
});

test('who pays is sent only when it is chosen', () => {
    const out = M.scenarioOptions(choices, {budget_percent: '40', budget_money: 'borrowing', carbon_money: ''});
    assert.equal(out.budget_percent, 40);
    assert.equal(out.budget_pays_for, 'electricity in homes');
    assert.equal(out.budget_money, 'borrowing');
    assert.ok(!('carbon_money' in out));
    assert.ok(!('budget_pays_for' in M.scenarioOptions(choices, {budget_pays_for: 'everything'})));
});

test('a repeat says who paid, and can choose again', () => {
    const form = {from: 'First try', budget_percent: '40'};
    assert.match(M.scenarioForm(choices, form, false), /As in “First try”: the budget pays 50% of the extra cost of everything; found in 60% transfers, 40% borrowing/);
    assert.ok(!('budget_percent' in M.scenarioOptions(choices, form)));
    const again = M.scenarioOptions(choices, {...form, pays: 'new'});
    assert.equal(again.pays, 'new');
    assert.equal(again.budget_percent, 40);
    assert.equal(M.paysText({}), 'customers pay');
});

test('a name is taken by its folder, also by a stopped run or another case, and only then is it replaced', () => {
    const some = {...choices, taken: ['no-coal-by-2040']};
    assert.ok(M.scenarioState(some, {}).taken && M.scenarioState(some, {}).off);
    assert.equal(M.scenarioOptions(some, {replace: true}).replace, true);
    assert.ok(!('replace' in M.scenarioOptions(some, {replace: true, named: true, name: 'New'})));
    assert.ok(M.scenarioState(some, {named: true, name: '!!!'}).off);
    assert.ok(M.scenarioState(choices, {named: true, name: 'FIRST try'}).taken);       // the same folder as "First try"
});

test('a copy of a connected case is explained', () => {
    const some = {...choices, cases: [...choices.cases, {name: 'Mine', linked: false, runs: [], copy_of: 'Open_linked'}]};
    assert.match(M.scenarioForm(some, {}, false), /“Mine” is a copy of “Open_linked”/);
    assert.ok(!M.connectForm(some, {}, false).includes('Mine'));
});

test('nothing to run, a taken name, or a job that runs keep the button off', () => {
    const off = html => /data-act="run" disabled/.test(html);
    assert.ok(!off(M.scenarioForm(choices, {}, false)));
    assert.ok(off(M.scenarioForm(choices, {clews: 'none', og: 'none'}, false)));
    assert.ok(off(M.scenarioForm(choices, {named: true, name: 'First try'}, false)));
    assert.ok(!off(M.scenarioForm(choices, {named: true, name: 'First try', replace: true}, false)));
    assert.ok(off(M.scenarioForm(choices, {}, true)));
});

test('the right side shows a page, or plain words, or everything after a failure', () => {
    assert.deepEqual(M.jobView({state: 'done', page: 'a/results.html', text: 'x'}), {page: 'a/results.html'});
    assert.deepEqual(M.jobView({state: 'running', text: 'log'}), {steps: ['Comparing the two models']});
    let steps = M.jobView({state: 'running', text: '[og_runner] x ...\nCLEWS solves <A>, 1 of 2 ...\n  ok\nCLEWS solves B, 2 of 2 ...'}).steps;
    assert.deepEqual(steps, ['Comparing the two models', 'CLEWS solves <A>, 1 of 2', 'CLEWS solves B, 2 of 2']);
    let list = M.stepList(steps);
    assert.ok(list.includes('&lt;A&gt;') && list.match(/fa-check/g).length == 2 && /ogl-now[^>]*><i class="fa fa-cog fa-spin"><\/i> CLEWS solves B/.test(list));
    assert.deepEqual(M.jobView({state: 'done', dry: true, text: '[og_runner] x\nIn CLEWS\n'}), {text: 'In CLEWS'});
    assert.deepEqual(M.jobView({state: 'failed', page: 'a.html', text: '[og_runner] x\nERROR'}), {text: '[og_runner] x\nERROR'});
    assert.deepEqual(M.jobView({state: 'none'}), {});
    let done = {state: 'done', command: 'connect', text: 'CLEWS solves B ...\n\n<My>_linked is ready in MUIOGO. It has A_LINKED.\nMake policies there'};
    let view = M.jobView(done);
    list = M.stepList(view.steps, view.made, view.said);
    assert.equal(M.madeCase(done), '<My>_linked');
    assert.ok(list.includes('<b>&lt;My&gt;_linked is ready.</b>') && !/ogl-now|comes here|<My>/.test(list) && list.match(/fa-check/g).length == 2);
    assert.ok(!('made' in M.jobView({...done, state: 'running'})) && M.madeCase({...done, command: 'simulate'}) == '');
});

test('names from a case cannot add markup', () => {
    const bad = structuredClone(choices);
    bad.cases[1].runs[1].about = '<img src=x onerror=alert(1)>';
    bad.cases[1].scenarios = ['"><script>'];
    const html = M.scenarioForm(bad, {}, false);
    assert.ok(!html.includes('<img') && !html.includes('<script>'));
    assert.ok(!M.jobLine({state: 'done', title: '<b>x', seconds: 5}).includes('<b>'));
});

test('time reads as people say it', () => {
    assert.deepEqual([5, 90, 3900].map(x => M.clock(x).replaceAll('\u00a0', ' ')), ['5 s', '1 min', '1 h 5 min']);
});
