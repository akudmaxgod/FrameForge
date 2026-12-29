import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { randomUUID, webcrypto } from 'node:crypto';
import vm from 'node:vm';
import { accountText, openMissingTabs, openedText, queueSummary } from '../imagegen/static/flow-queue.mjs';

const source = readFileSync(new URL('../imagegen/static/frameforge-flow-v1.user.js', import.meta.url), 'utf8');
const ORIGIN = 'https://app.scf.usercontent.goog';

// A Flow tab with the real bridge script; the server side is imitated the way
// flow_queue.project_for_tab answers it.
function openTab(path, values, { opened, scenes = 0, flowReply = () => null, imageMs = 1 } = {}) {
    const nodes = [], events = {}, ticks = [], tab = { nodes, asked: [], beats: [], uploads: [], sent: 0, command: null };
    const answer = (method, url, data, headers) => {
        const route = url.split('?')[0];
        if (route === '/api/projects/current') { tab.asked.push(headers); return { project_id: headers['X-Flow-Running'] || opened.project }; }
        if (route.endsWith('/prompts')) return { scenes: Array.from({ length: scenes }, (_, i) => ({ scene_id: 's' + i, position: i + 1, ready_for_flow: true, flow_prompt: 'frame ' + i,
            flow_prompt_version: 'source-scene-wire/1', references: [], google_queue_enabled: true, current_revision: 1, has_image: tab.uploads.some(item => item.id === 's' + i) })) };
        if (route === '/api/bridge/v1/heartbeat') { tab.beats.push(data); const command = tab.command?.id === data.ack_command_id ? null : tab.command; return { owns_adapter: true, image_concurrency_limit: 12, command }; }
        if (route === '/api/settings') return { flow_image_model: '🍌 Nano Banana 2' };
        if (route === '/api/bridge/v1/admission') return { allowed: true };
        if (route.endsWith('/upload')) { tab.uploads.push({ id: route.split('/')[3], ...data }); return { asset_id: 'a' }; }
        return { ok: true };
    };
    const peer = { postMessage(message) {
        const reply = (data, ms = 0) => setTimeout(() => events.message({ source: peer, origin: ORIGIN, data: { channel: 'frameforge.bridge.v1', requestId: message.requestId, ...data } }), ms);
        if (message.type === 'ping') return reply({ type: 'pong' });
        if (message.type !== 'generate') return;
        const error = flowReply(++tab.sent);
        reply(error ? { type: 'error', error } : { type: 'result', result: { mediaId: 'm', mimeType: 'image/png', base64: 'iVBORw0KGgo=' } }, imageMs);
    } };
    const context = vm.createContext({
        console: { log() {}, warn() {}, error() {} }, URL, URLSearchParams, TextEncoder, AbortController, AbortSignal, atob, clearTimeout,
        setTimeout: (fn, ms) => { setTimeout(fn, ms === 5000 || ms >= 90000 ? 20000 : Math.min(2, ms || 0)).unref(); return 0; },
        setInterval: fn => { ticks.push(fn); return 0; }, crypto: { randomUUID, subtle: webcrypto.subtle },
        location: { pathname: path, origin: 'https://flow.google.com' },
        document: { querySelectorAll: () => [{ src: ORIGIN + '/x', contentWindow: peer }], body: { append() {} },
            createElement: () => { const node = { style: {}, append() {}, addEventListener(event, fn) { node[event] = fn; } }; nodes.push(node); return node; } },
        window: { addEventListener: (event, fn) => { events[event] = fn; } }, GM_openInTab() {}, confirm: () => false,
        GM_getValue: (key, fallback) => values.has(key) ? structuredClone(values.get(key)) : fallback,
        GM_setValue: (key, value) => values.set(key, value == null ? value : JSON.parse(JSON.stringify(value))), GM_deleteValue: key => values.delete(key),
        GM_xmlhttpRequest: request => { const value = answer(request.method, request.url.replace('http://127.0.0.1:8765', ''), request.data ? JSON.parse(request.data) : undefined, request.headers); setImmediate(() => request.onload({ status: 200, responseText: JSON.stringify(value) })); },
    });
    vm.runInContext(source, context);
    events.message({ source: peer, origin: ORIGIN, data: { channel: 'frameforge.bridge.v1', type: 'ready', imageConcurrency: 4 } });
    tab.tick = () => ticks.forEach(fn => fn());
    return tab;
}
const until = async (check, text) => { for (let i = 0; i < 400; i++) { if (check()) return; await new Promise(done => setTimeout(done, 5)); } assert.fail(text); };
const start = project => ({ id: 'c-' + project, action: 'start', project_id: project, images_only: true, batch_stage: 'scenes' });

test('a running tab keeps its project when another one is opened in Mirage', async () => {
    const opened = { project: 'p1' }, tab = openTab('/project/f1/tool/t', new Map(), { opened, scenes: 8, imageMs: 15 });
    tab.command = start('p1'); tab.tick();
    await until(() => tab.uploads.length > 0, 'the queue did not start');
    opened.project = 'p2';
    for (let i = 0; i < 4; i++) { tab.tick(); await new Promise(done => setTimeout(done, 5)); }
    await until(() => tab.uploads.length === 8, 'frames were lost after another project was opened');
    assert.ok(tab.uploads.every(item => item.project_id === 'p1'), 'every upload names its own project');
    assert.ok(tab.asked.some(headers => headers['X-Flow-Running'] === 'p1' && headers['X-Flow-Project'] === 'f1'));
    assert.ok(tab.beats.every(beat => beat.own_project === true));
});

test('an idle tab does not claim any project', async () => {
    const tab = openTab('/u/1/project/f2/tool/t', new Map(), { opened: { project: 'p1' } });
    tab.tick(); await until(() => tab.beats.length > 0, 'no heartbeat');
    assert.equal(tab.asked.at(-1)['X-Flow-Running'], undefined);
    assert.equal(tab.beats.at(-1).will_resume, false);
});

test('a Google check in one account does not stop the other', async () => {
    const values = new Map(), opened = { project: 'p1' };
    const suspicious = { message: 'unusual activity', code: 'PUBLIC_ERROR_UNUSUAL_ACTIVITY', remoteReply: true };
    const one = openTab('/project/f1/tool/t', values, { opened, scenes: 3, flowReply: () => suspicious });
    one.command = start('p1'); one.tick();
    await until(() => { one.tick(); return one.beats.at(-1)?.provider_hold; }, 'the first account did not stop');
    const caution = values.get('ff-flow-v1-caution');
    assert.equal(caution.level, 1, 'the warned account works slower for the next hours');
    assert.ok(caution.until > Date.now() + 11 * 3600 * 1000);
    assert.equal(values.get('ff-flow-v1-caution:u1'), undefined);
    const two = openTab('/u/1/project/f2/tool/t', values, { opened, scenes: 3 });
    two.command = start('p1'); two.tick();
    await until(() => two.uploads.length === 3, 'the second account was stopped too');
    const same = openTab('/project/f3/tool/t', values, { opened, scenes: 3 });
    same.tick(); await until(() => same.beats.length > 0, 'no heartbeat');
    assert.equal(same.beats.at(-1).provider_hold, true, 'another project of the same account waits as before');
});

test('a warned account sends one frame at a time after repeated warnings', async () => {
    const values = new Map([['ff-flow-v1-caution', { level: 3, until: Date.now() + 3600000 }]]);
    const tab = openTab('/project/f1/tool/t', values, { opened: { project: 'p1' }, scenes: 6, imageMs: 15 });
    tab.command = start('p1'); tab.tick();
    await until(() => tab.uploads.length > 0, 'the queue did not start');
    await new Promise(done => setTimeout(done, 100));
    assert.ok(tab.uploads.length < 6, 'there is a rest between the frames');
});

test('the user switches a warned account to the normal pace while the queue runs', async () => {
    const values = new Map([['ff-flow-v1-caution', { level: 3, until: Date.now() + 3600000 }]]);
    const tab = openTab('/project/f1/tool/t', values, { opened: { project: 'p1' }, scenes: 6, imageMs: 15 });
    tab.command = start('p1'); tab.tick();
    await until(() => tab.uploads.length > 0, 'the queue did not start');
    const button = tab.nodes.find(node => node.textContent === 'Обычный режим');
    assert.equal(button.hidden, false);
    button.click();
    assert.equal(button.textContent, 'Бережный режим');
    await until(() => tab.uploads.length === 6, 'the rest between frames did not end');
    assert.equal(values.get('ff-flow-v1-normal-pace'), true);
    button.click();
    assert.equal(button.textContent, 'Обычный режим');
});

test('the pace button is hidden without a warning, and a warning pauses the normal pace too', async () => {
    const calm = openTab('/project/f1/tool/t', new Map(), { opened: { project: 'p1' }, scenes: 1 });
    calm.command = start('p1'); calm.tick();
    await until(() => calm.uploads.length === 1, 'the queue did not start');
    assert.equal(calm.nodes.find(node => node.textContent === 'Обычный режим').hidden, true);
    const suspicious = { message: 'unusual activity', code: 'PUBLIC_ERROR_UNUSUAL_ACTIVITY', remoteReply: true };
    const values = new Map([['ff-flow-v1-normal-pace', true]]);
    const tab = openTab('/project/f1/tool/t', values, { opened: { project: 'p1' }, scenes: 3, flowReply: () => suspicious });
    tab.command = start('p1'); tab.tick();
    await until(() => { tab.tick(); return tab.beats.at(-1)?.provider_hold; }, 'the queue did not stop');
});

test('queue texts', () => {
    const entry = (state, title = 'А', extra = {}) => ({ state, title, ready: 3, total: 9, ...extra });
    assert.equal(queueSummary({ paused: false, entries: [] }), '');
    assert.equal(queueSummary({ paused: false, entries: [entry('running'), entry('running', 'Б'), entry('waiting')] }), 'Очередь: в работе «А» 3 из 9, «Б» 3 из 9, ждёт 1');
    assert.match(queueSummary({ paused: true, entries: [entry('problem'), entry('waiting'), entry('waiting')] }), /остановлена: ждут 2, требует внимания: 1/);
    const titles = new Map([['p', 'Кино']]);
    assert.match(accountText({ role: 'backup', name: 'резервный аккаунт', open: false }, titles), /Резервный аккаунт: вкладка Flow не открыта/);
    assert.match(accountText({ role: 'primary', name: 'основной аккаунт', open: true, project_id: 'p' }, titles), /занят проектом «Кино»/);
    assert.match(accountText({ role: 'account3', name: 'аккаунт 3', open: true, outdated: true }, titles), /обновите мост/);
});

test('missing Flow tabs are opened from the click and blocked ones are given back', async () => {
    const open = [{ role: 'backup', name: 'резервный аккаунт', url: 'b' }, { role: 'account3', name: 'аккаунт 3', url: 'c' }];
    const calls = [], api = helper => async (path, data) => { calls.push([path, data]); return data.failed ? { open: [], helper } : { open, helper }; };
    const all = await openMissingTabs({ api: api(false), openWindow: () => true });
    assert.equal(calls.length, 1); assert.match(openedText(all), /Открыл вкладки Flow: резервный аккаунт, аккаунт 3/);
    const one = await openMissingTabs({ api: api(false), openWindow: url => url === 'b' });
    assert.deepEqual(calls.at(-1)[1], { failed: ['account3'] }); assert.match(openedText(one), /не дал открыть вкладки Flow: аккаунт 3/);
    assert.match(openedText(await openMissingTabs({ api: api(true), openWindow: () => false })), /через мост/);
    assert.equal(openedText(await openMissingTabs({ api: async () => { throw Error('404'); }, openWindow: () => true })), '');
});
