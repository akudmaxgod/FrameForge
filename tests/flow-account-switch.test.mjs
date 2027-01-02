import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { randomUUID, webcrypto } from 'node:crypto';
import vm from 'node:vm';

const source = readFileSync(new URL('../imagegen/static/frameforge-flow-v1.user.js', import.meta.url), 'utf8');
const ORIGIN = 'https://app.scf.usercontent.goog';
const BACKUP = 'https://flow.google.com/u/1/project/backup/tool/t2';

// One FrameForge server, one shared Tampermonkey storage and two Flow tabs.
function world(count, flowReply) {
    const w = { sentAt: [], imports: [], importedAt: [], values: new Map(), owner: null, command: null, asked: [], opened: [], failover: () => ({ switched: false }), tabs: {},
        scenes: Array.from({ length: count }, (_, i) => ({ scene_id: 's' + i, position: i + 1, ready_for_flow: true, flow_prompt: 'frame ' + i,
            flow_prompt_version: 'source-scene-wire/1', references: [], google_queue_enabled: true, current_revision: 1, has_image: false })) };
    w.missing = () => w.scenes.filter(scene => !scene.has_image).length;
    w.open = (name, path) => {
        const nodes = [], events = {}, sent = [], ticks = [];
        const answer = (method, url, data) => {
            const route = url.split('?')[0];
            if (route === '/api/projects') return [{ id: 'p', title: 'Now' }];
            if (route === '/api/projects/current') return { project_id: 'p' };
            if (route === '/api/projects/p/prompts') return { scenes: w.scenes, characters: w.cast || [] };
            if (route === '/api/bridge/v1/heartbeat') {
                if (data.claim_adapter || !w.owner) w.owner = data.adapter_instance_id;
                const owns = w.owner === data.adapter_instance_id;
                if (owns && w.command?.id === data.ack_command_id) w.command = null;
                return { owns_adapter: owns, image_concurrency_limit: 12, command: owns ? w.command : null };
            }
            if (route === '/api/bridge/v1/failover') { w.asked.push(data); return w.failover(data); }
            if (route === '/api/settings') return { flow_image_model: '🍌 Nano Banana 2' };
            if (route === '/api/editorial-capabilities') return { flow_unknown_frame_recovery: true, park_unknown_flow_admission: true, flow_release_lost: true };
            if (route === '/api/bridge/v1/admission') return { allowed: true };
            if (route.endsWith('/upload')) { w.scenes.find(scene => scene.scene_id === route.split('/')[3]).has_image = true; return { asset_id: 'a' }; }
            return { ok: true };
        };
        const peer = { postMessage(message) {
            const reply = data => setImmediate(() => events.message({ source: peer, origin: ORIGIN, data: { channel: 'frameforge.bridge.v1', requestId: message.requestId, ...data } }));
            if (message.type === 'ping') return reply({ type: 'pong' });
            if (message.type === 'import_source_image') {
                w.imports.push(message.scene_id); w.importedAt.push(Date.now());
                const done = () => { reply({ type: 'source_image_imported', result: undefined, mediaId: 'm-' + message.scene_id, scene_id: message.scene_id, source_image_asset_id: message.source_image_asset_id }); };
                const wait = w.slowImport?.[message.scene_id]; if (wait) setTimeout(done, wait); else done();
                return;
            }
            if (message.type !== 'generate') return;
            sent.push(message.position); w.sentAt.push(Date.now());
            if (w.mute?.(message.position)) { w.muted = [...(w.muted || []), message.position]; return; }
            const error = flowReply(name, sent.length);
            reply(error ? { type: 'error', error } : { type: 'result', result: { mediaId: 'm', mimeType: 'image/png', base64: 'iVBORw0KGgo=' } });
        } };
        const id = name + '-tab'; let first = true;
        const context = vm.createContext({
            console: { log() {}, warn() {}, error() {} }, URL, URLSearchParams, TextEncoder, AbortController, AbortSignal, atob, clearTimeout, navigator: w.navigator,
            setTimeout: (fn, ms) => { setTimeout(fn, w.realGap && ms === 1000 ? ms : ms === 5000 || ms === 90000 || ms >= 200000 ? 20000 : Math.min(2, ms || 0)).unref(); return 0; },
            setInterval: fn => { ticks.push(fn); return 0; },
            crypto: { randomUUID: () => { if (first) { first = false; return id; } return randomUUID(); }, subtle: webcrypto.subtle },
            location: { pathname: path, origin: 'https://flow.google.com' },
            document: { querySelectorAll: () => [{ src: ORIGIN + '/x', contentWindow: peer }], body: { append() {}, get innerText() { return w.page?.[name] || ''; } },
                createElement: () => { const node = { style: {}, append() {}, addEventListener(event, fn) { node[event] = fn; } }; nodes.push(node); return node; } },
            window: { addEventListener: (event, fn) => { events[event] = fn; } },
            GM_getValue: (key, fallback) => w.values.has(key) ? w.values.get(key) : fallback,
            GM_setValue: (key, value) => w.values.set(key, value == null ? value : JSON.parse(JSON.stringify(value))), GM_deleteValue: key => w.values.delete(key),
            GM_openInTab: url => { w.opened.push(url); w.onOpen?.(url); },
            GM_xmlhttpRequest: request => setImmediate(() => request.onload({ status: 200, response: new Uint8Array([1, 2, 3]).buffer, responseText: JSON.stringify(
                answer(request.method, request.url.replace('http://127.0.0.1:8765', ''), request.data && JSON.parse(request.data))) })),
        });
        vm.runInContext(source, context);
        events.message({ source: peer, origin: ORIGIN, data: { channel: 'frameforge.bridge.v1', type: 'ready', imageConcurrency: 12 } });
        const beat = setInterval(() => ticks.forEach(fn => fn()), 5);
        return w.tabs[name] = { id, sent, beat, start: () => nodes.find(node => /старт/.test(node.textContent || '')).click(),
            press: text => nodes.find(node => node.textContent === text).click(),
            screen: () => nodes.map(node => node.textContent).filter(Boolean).join(' | ') };
    };
    w.close = () => Object.values(w.tabs).forEach(tab => clearInterval(tab.beat));
    w.until = async check => { for (let i = 0; i < 1500 && !check(); i++) await new Promise(resolve => setTimeout(resolve, 5)); return check(); };
    w.hand = to => data => { w.owner = to; w.command = { id: 'c' + w.asked.length, action: 'start', project_id: 'p', scene_ids: data.scene_ids, images_only: data.images_only, batch_stage: data.batch_stage };
        return { switched: true, account: 'резервный аккаунт' }; };
    return w;
}
const LIMIT = { name: 'Error', message: 'Вы достигли лимита на использование. Повторите попытку позже', code: 'X' };

test('a spent allowance moves the remaining frames to the backup account', async t => {
    const w = world(30, (tab, n) => tab === 'main' && n > 10 ? LIMIT : null); t.after(w.close);
    const main = w.open('main', '/project/main/tool/t1'); w.owner = main.id;
    const spare = w.open('spare', '/u/1/project/backup/tool/t2');
    w.failover = w.hand(spare.id);
    await main.start();
    assert.equal(w.asked[0].kind, 'limit');
    assert.match(main.screen(), /Очередь передана: резервный аккаунт/);
    assert.ok(await w.until(() => w.missing() === 0), spare.screen());
    assert.ok(spare.sent.length >= 18 && spare.sent.length <= 20, 'only the missing frames are generated: ' + spare.sent.length);
});

test('a closed backup tab is opened and then continues', async t => {
    const w = world(14, tab => tab === 'main' ? LIMIT : null); t.after(w.close);
    const main = w.open('main', '/project/main/tool/t1'); w.owner = main.id;
    w.failover = data => w.tabs.spare ? w.hand(w.tabs.spare.id)(data) : { switched: false, open_url: BACKUP };
    w.onOpen = () => w.open('spare', '/u/1/project/backup/tool/t2');
    await main.start();
    assert.deepEqual(w.opened, [BACKUP]);
    assert.ok(await w.until(() => w.missing() === 0), w.tabs.spare?.screen());
});

test('an account that stays silent is replaced after a few attempts', async t => {
    const w = world(20, tab => tab === 'main' ? { name: 'GenerationError', message: 'Internal hiccup', code: 'FLOW_UNKNOWN_ERROR' } : null); t.after(w.close);
    const main = w.open('main', '/project/main/tool/t1'); w.owner = main.id;
    const spare = w.open('spare', '/u/1/project/backup/tool/t2');
    w.failover = w.hand(spare.id);
    await main.start();
    assert.equal(w.asked[0].kind, 'silent');
    assert.ok(main.sent.length < 40, 'spent ' + main.sent.length);
    assert.ok(await w.until(() => w.missing() === 0), spare.screen());
});

const NO_FILE = { name: 'Error', message: 'Flow image response has no transferable bytes for mediaId 2904eaaf-802d-483d-9553-bb7fcd8aff8b: Error: ERR_UNAVAILABLE_BYTES', code: 'X' };

test('pictures without a file and the limit window move the queue at once', async t => {
    const w = world(40, (tab, n) => tab === 'main' && n > 10 ? NO_FILE : null); t.after(w.close);
    w.page = { main: 'Вы достигли лимита на использование.\nПовторите попытку позже.\nЗакрыть' };
    const main = w.open('main', '/project/main/tool/t1'); w.owner = main.id;
    const spare = w.open('spare', '/u/1/project/backup/tool/t2');
    w.failover = w.hand(spare.id);
    await main.start();
    assert.equal(w.asked[0].kind, 'limit');
    assert.ok(main.sent.length <= 26, 'spent ' + main.sent.length);
    assert.ok(await w.until(() => w.missing() === 0), spare.screen());
});

test('pictures without a file change the account after one round even without the window', async t => {
    const w = world(40, tab => tab === 'main' ? NO_FILE : null); t.after(w.close);
    const main = w.open('main', '/project/main/tool/t1'); w.owner = main.id;
    const spare = w.open('spare', '/u/1/project/backup/tool/t2');
    w.failover = w.hand(spare.id);
    await main.start();
    assert.equal(w.asked[0].kind, 'silent');
    assert.ok(main.sent.length <= 30, 'spent ' + main.sent.length);
    assert.ok(await w.until(() => w.missing() === 0), spare.screen());
});

test('a warning shown only on the page of Flow stops the queue at once', async t => {
    const w = world(40, (tab, n) => n > 10 ? { name: 'Error', message: 'Generation failed', code: 'X' } : null); t.after(w.close);
    w.page = { main: 'Мы заметили подозрительную активность. Повторите попытку позже.' };
    const main = w.open('main', '/project/main/tool/t1'); w.owner = main.id;
    await main.start();
    assert.ok(main.sent.length <= 26, 'sent ' + main.sent.length);
    assert.ok(w.values.get('ff-flow-v1-provider-hold'), main.screen());
    assert.equal(w.values.get('ff-flow-v1-caution').level, 1);
    assert.equal(w.asked.length, 0, 'the warning does not move the work to another account');
});

test('a check that came in another Flow project does not lock this one', async t => {
    const w = world(4, () => null); t.after(w.close);
    const hold = 'ff-flow-v1-provider-hold';
    w.values.set(hold, { recordedAt: 1, requestId: 'r', flowProject: 'gone', projectId: 'deleted' });
    const main = w.open('main', '/project/main/tool/t1'); w.owner = main.id;
    main.press('Проверка в Flow завершена');
    assert.deepEqual(w.opened, ['https://flow.google.com/project/gone']);
    assert.match(main.screen(), /ещё раз нажмите/);
    await new Promise(resolve => setTimeout(resolve, 60));
    assert.ok(w.values.get(hold), 'one press only opens that project');
    main.press('Проверка в Flow завершена');
    assert.ok(await w.until(() => !w.values.get(hold)), main.screen());
    assert.equal(w.opened.length, 1);
    assert.equal(main.sent.length, 0, 'nothing is sent until the user starts the queue');
});

test('a check that stopped one story does not hold another one', async t => {
    const w = world(4, () => null); t.after(w.close);
    const hold = 'ff-flow-v1-provider-hold';
    w.values.set(hold, { recordedAt: 1, requestId: 'r', flowProject: 'main', projectId: 'old' });
    const main = w.open('main', '/project/main/tool/t1'); w.owner = main.id;
    const key = vm.runInNewContext(source.match(/const RECOVERY_STORE=[^;]+;/)[0] + 'RECOVERY_STORE') + ':main';
    const old = { enabled: false, pausedByProvider: true, projectId: 'old', args: [['s1'], null, true] };
    w.values.set(key, old);
    main.press('Проверка в Flow завершена');
    assert.ok(await w.until(() => !w.values.get(hold)), main.screen());
    assert.match(main.screen(), /Очередь прежнего проекта сохранена/);
    assert.equal(main.sent.length, 0, 'nothing is sent until the user starts the queue');
    assert.deepEqual(w.values.get(key + ':old'), old, 'the old queue keeps its place');
    await main.press('ФФ: старт / продолжить');
    assert.ok(await w.until(() => w.missing() === 0), main.screen());
    assert.deepEqual(w.values.get(key + ':old'), old);
});

test('a few slow gaps do not hold the frames after them', async t => {
    const w = world(12, () => null); t.after(w.close);
    for (const scene of w.scenes) if (scene.position > 2 && scene.position < 6) scene.has_image = true;
    w.mute = position => position <= 2;
    const main = w.open('main', '/project/main/tool/t1'); w.owner = main.id;
    void main.start();
    assert.ok(await w.until(() => w.missing() === 2), main.screen());
    assert.deepEqual([...new Set(w.muted)].sort(), [1, 2]);
    assert.deepEqual(main.sent.slice(0, 2), [1, 2], 'the gaps still leave first');
});

test('the tab holds a lock only while the queue works', async t => {
    const w = world(4, () => null); t.after(w.close);
    let held = 0, taken = 0;
    w.navigator = { locks: { request: async (name, work) => { held++; taken++; try { return await work(); } finally { held--; } } } };
    const main = w.open('main', '/project/main/tool/t1'); w.owner = main.id;
    assert.equal(taken, 0);
    await main.start();
    await new Promise(resolve => setTimeout(resolve, 10));
    assert.equal(w.missing(), 0); assert.equal(taken, 1); assert.equal(held, 0);
});

test('ready portraits load five seconds apart, in threes, and only those the frames need', async t => {
    const w = world(12, () => null); t.after(w.close);
    w.cast = Array.from({ length: 20 }, (_, i) => ({ id: 'c' + i, name: 'Hero ' + i, locked: true, portrait: 'a' + i, portrait_url: '/api/assets/a' + i }));
    w.scenes.forEach((scene, i) => { const n = i % 4; scene.references = [{ type: 'character', id: 'c' + n, name: 'Hero ' + n, asset_id: 'a' + n, url: '/api/assets/a' + n }]; });
    w.slowImport = { c0: 17000 };      // the first one is still loading when the turn of the fourth comes
    const main = w.open('main', '/project/main/tool/t1'); w.owner = main.id;
    await main.start();
    assert.equal(w.missing(), 0, main.screen());
    assert.deepEqual([...w.imports].sort(), ['c0', 'c1', 'c2', 'c3'], 'nobody twice, nobody without a frame');
    const at = w.importedAt.map(time => time - w.importedAt[0]);
    assert.ok(at[1] >= 4900 && at[1] < 8000 && at[2] - at[1] >= 4900 && at[2] < 14000, 'five seconds apart: ' + at);
    assert.ok(at[3] >= 16900, 'the fourth waits until all three are loaded: ' + at);
});

test('pictures leave a second apart although many slots are free', async t => {
    const w = world(5, () => null); t.after(w.close);
    w.realGap = true;
    const main = w.open('main', '/project/main/tool/t1'); w.owner = main.id;
    await main.start();
    assert.equal(w.missing(), 0, main.screen());
    assert.equal(main.sent.length, 5, 'no frame is sent twice');
    const gaps = w.sentAt.slice(1).map((time, i) => time - w.sentAt[i]);
    assert.ok(gaps.every(gap => gap >= 950 && gap < 2500), 'gaps: ' + gaps);
});

test('an old limit window alone never moves a queue that works', async t => {
    const w = world(20, () => null); t.after(w.close);
    w.page = { main: 'Вы достигли лимита на использование.' };
    const main = w.open('main', '/project/main/tool/t1'); w.owner = main.id;
    await main.start();
    assert.equal(w.missing(), 0);
    assert.equal(w.asked.length, 0);
});

test('without a second account the queue keeps its place and waits', async t => {
    const w = world(5, () => LIMIT); t.after(w.close);
    const main = w.open('main', '/project/main/tool/t1'); w.owner = main.id;
    await main.start();
    assert.equal(w.opened.length, 0);
    assert.match(main.screen(), /ограничил частоту/);
});

test('a Google activity check never triggers a switch', async t => {
    const w = world(5, () => ({ name: 'Error', message: 'Unusual activity detected', code: 'UNUSUAL_ACTIVITY' })); t.after(w.close);
    const main = w.open('main', '/project/main/tool/t1'); w.owner = main.id;
    w.failover = () => { throw Error('must not be asked'); };
    await main.start();
    assert.equal(w.asked.length, 0);
    assert.equal(w.opened.length, 0);
});
