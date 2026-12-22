import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { randomUUID, webcrypto } from 'node:crypto';
import vm from 'node:vm';

const source = readFileSync(new URL('../imagegen/static/frameforge-flow-v1.user.js', import.meta.url), 'utf8');
const SILENT = 'Flow не ответил за 4 минуты. Проверьте результат в Flow.';

function loadBridge() {
    const bridge = vm.createContext({
        console: { log() {}, warn() {}, error() {} }, setTimeout, clearTimeout,
        URLSearchParams, TextEncoder, crypto: { randomUUID, subtle: webcrypto.subtle },
        location: { pathname: '/project/flow_main', origin: 'https://flow.google.com' },
        document: { createElement: () => ({ style: {}, append() {}, addEventListener() {} }), body: { append() {} } },
        window: { addEventListener() {} }, GM_getValue: (_, fallback) => fallback, GM_xmlhttpRequest() {}, setInterval() {},
    });
    vm.runInContext(source, bridge);
    return bridge.FFBridgeQueue;
}

// The server rules that matter here: a lost answer leaves the request
// «uncertain», one reserve attempt is allowed, and then the frame is refused.
function fixture(count, flow, extra = {}) {
    const bridge = loadBridge();
    const state = { projectId: 'p', flowProject: 'f', done: [], refs: {}, refAssets: {}, flowImageModel: '🍌 Nano Banana 2' };
    const scenes = Array.from({ length: count }, (_, i) => ({ scene_id: 's' + (i + 1), position: i + 1, ready_for_flow: true,
        flow_prompt: 'frame ' + (i + 1), flow_prompt_version: 'source-scene-wire/1', references: [], google_queue_enabled: true, current_revision: 1 }));
    const rows = new Map(), reserve = new Map(), sent = [], delays = [], notes = [], softened = [];
    const clock = { waited: 0 };
    const uncertain = id => [...rows.values()].filter(row => row.scene === id && row.state === 'uncertain');
    const api = async (method, url, data) => {
        const route = url.split('?')[0];
        if (route === '/api/projects/p/prompts') return { scenes: scenes.map(scene => ({ ...scene })) };
        if (route === '/api/projects/current') return { project_id: 'p' };
        if (route === '/api/bridge/v1/admission') {
            const lost = uncertain(data.scene_id);
            if (reserve.has(data.scene_id) || (lost.length && !data.recover_unknown)) return { allowed: false, state: 'needs_resolution', reason: 'резервная генерация уже использована' };
            rows.set(data.request_id, { scene: data.scene_id, state: 'reserved' });
            if (lost.length) { reserve.set(data.scene_id, data.request_id); return { allowed: true, recovery_of: 'old' }; }
            return { allowed: true };
        }
        if (route === '/api/bridge/v1/admission/failure') {
            const row = rows.get(data.request_id);
            if (row) row.state = data.code === 'RESULT_UNKNOWN' ? 'uncertain' : 'failed';
            return { ok: true };
        }
        if (route === '/api/bridge/v1/admission/recovery-retry') return { allowed: false };
        if (route === '/api/bridge/v1/admission/release-lost') {
            for (const row of uncertain(data.scene_id)) row.state = 'abandoned';
            reserve.delete(data.scene_id);
            return { ok: true };
        }
        if (route === '/api/bridge/v1/soften-prompt') { softened.push(data); return { prompt: 'softer ' + data.prompt }; }
        throw Error('unexpected ' + method + ' ' + url);
    };
    const options = { project_id: 'p', state, save() {}, tell: text => notes.push(text), api, fillMissing: true, parkUnconfirmed: true,
        unresolvedScenes: [], failedScenePositions: new Set(), continuityWaiting: new Set(), imageConcurrency: 12,
        MAX_SCENE_RETRIES: 1, MAX_SDK_SCENE_RETRIES: 2,
        sleepFn: async ms => { delays.push(ms); clock.waited += ms; },
        generateImageFn: async job => {
            sent.push(job.position);
            await new Promise(resolve => setImmediate(resolve));
            await flow(job, { sent, clock });
            return { base64: 'iVBORw0KGgo=', mediaId: 'm' + job.position, mimeType: 'image/png' };
        },
        uploadSavedFn: async local => {
            scenes.find(scene => scene.scene_id === local.job.id).has_image = true;
            rows.get(local.job.requestId).state = 'uploaded';
            local.job = null; local.result = null;
        }, ...extra };
    const missing = () => scenes.filter(scene => !scene.has_image).map(scene => scene.position);
    return { bridge, state, scenes, options, sent, delays, notes, softened, clock, rows, reserve, missing, run: () => bridge.processBridgeQueue(options) };
}

const silent = () => { throw Error(SILENT); };
const refused = () => { const error = Error('ERR_GEN_FAILED'); error.flow = { code: 'ERR_GEN_FAILED', message: 'ERR_GEN_FAILED', remoteReply: true }; throw error; };

test('frames lost while Flow was silent are generated without the user', async () => {
    const f = fixture(109, (job, { clock }) => { if (job.position > 30 && clock.waited < 120000) silent(); });
    await f.run();
    assert.deepEqual(f.missing(), []);
    assert.equal(f.options.failedScenePositions.size, 0);
    assert.ok(f.notes.some(text => /Повторю сам через/.test(text)));
});

test('a silent Flow does not swallow the rest of the plan', async () => {
    const f = fixture(109, (job, { clock }) => { if (job.position > 30 && clock.waited < 60000) silent(); });
    await f.run();
    const lost = f.sent.length - 109;
    assert.deepEqual(f.missing(), []);
    assert.ok(lost <= 40, 'only a few requests may be spent on a silent Flow, spent ' + lost);
});

test('frames whose reserve attempt is already spent start over', async () => {
    const f = fixture(6, () => {});
    for (const id of ['s2', 's3']) {
        f.rows.set('old-' + id, { scene: id, state: 'uncertain' }); f.rows.set('new-' + id, { scene: id, state: 'uncertain' });
        f.reserve.set(id, 'new-' + id);
    }
    await f.run();
    assert.deepEqual(f.missing(), []);
});

test('a request Flow still works on is not duplicated', async () => {
    const f = fixture(1, () => {}, { retrieveImageBatchFn: async jobs => jobs.map(job => f.clock.waited < 60000
        ? { requestId: job.requestId, status: 'running' }
        : { requestId: job.requestId, status: 'ready', result: { base64: 'iVBORw0KGgo=', mediaId: 'late', mimeType: 'image/png' } }) });
    f.rows.set('live', { scene: 's1', state: 'reserved' });
    f.state.sceneTasks = { 's1:1': { result: null, error: null, job: { id: 's1', kind: 'scenes', position: 1, requestId: 'live', scene_revision: 1,
        submissionPhase: 'sent', admissionEnabled: true, sentAt: Date.now() } } };
    f.options.unresolvedScenes.push({ id: 's1', position: 1, revision: 1, requestId: 'live', replaceable: false });
    await f.run();
    assert.deepEqual(f.sent, []);
    assert.deepEqual(f.missing(), []);
});

test('one refused frame does not hold the plan and gets a softer prompt', async () => {
    const f = fixture(20, job => { if (job.position === 3 && !job.prompt.startsWith('softer')) refused(); });
    f.scenes[9].has_image = true;
    await f.run();
    assert.deepEqual(f.missing(), []);
    assert.equal(f.softened.length, 1);
    assert.ok(f.sent.indexOf(20) < f.sent.lastIndexOf(3));
});

test('a dead Flow ends with the reason, a bounded number of requests and no lost frames', async () => {
    const f = fixture(40, silent);
    await f.run();
    assert.equal(f.options.fillReport.waiting.length, 40);
    assert.match(f.options.fillReport.reason, /не ответил/);
    assert.ok(f.sent.length < 120, 'sent ' + f.sent.length);
    assert.ok(f.clock.waited > 60 * 60000);
});

test('pause stops the automatic retries', async () => {
    let paused = false;
    const f = fixture(20, silent, { isPaused: () => paused });
    f.options.sleepFn = async () => { paused = true; };
    await f.run();
    assert.ok(f.sent.length <= 24);
    assert.equal(f.options.fillReport, undefined);
});

test('a frame that needs an edit is named and does not stop the others', async () => {
    const f = fixture(5, () => {});
    Object.assign(f.scenes[1], { ready_for_flow: false, flow_error: 'не закреплён эталон' });
    await f.run();
    assert.deepEqual(f.missing(), [2]);
    assert.equal(f.options.fillReport.blocked[0].reason, 'не закреплён эталон');
    assert.deepEqual(f.delays, []);
});

test('the start button alone brings every frame back after Flow answers with errors', async () => {
    const nodes = [], events = {}, values = new Map(), sent = [], origin = 'https://app.scf.usercontent.goog';
    const scenes = Array.from({ length: 30 }, (_, i) => ({ scene_id: 's' + i, position: i + 1, ready_for_flow: true, flow_prompt: 'frame ' + i,
        flow_prompt_version: 'source-scene-wire/1', references: [], google_queue_enabled: true, current_revision: 1, has_image: false }));
    let broken = 45, released = 0;
    const answer = (method, path, data) => {
        const route = path.split('?')[0];
        if (route === '/api/projects/current') return { project_id: 'p' };
        if (route === '/api/projects/p/prompts') return { scenes };
        if (route === '/api/bridge/v1/heartbeat') return { owns_adapter: true, image_concurrency_limit: 12 };
        if (route === '/api/settings') return { flow_image_model: '🍌 Nano Banana 2' };
        if (route === '/api/editorial-capabilities') return { flow_unknown_frame_recovery: true, park_unknown_flow_admission: true, flow_release_lost: true };
        if (route === '/api/bridge/v1/admission') return { allowed: true };
        if (route === '/api/bridge/v1/admission/release-lost') { released++; return { ok: true }; }
        if (route.endsWith('/upload')) { scenes.find(scene => scene.scene_id === route.split('/')[3]).has_image = true; return { asset_id: 'a' }; }
        return { ok: true };
    };
    const peer = { postMessage(message) {
        if (message.type === 'ping') setImmediate(() => events.message({ source: peer, origin, data: { channel: 'frameforge.bridge.v1', type: 'pong', requestId: message.requestId } }));
        if (message.type !== 'generate') return;
        sent.push(message.position);
        const failed = broken-- > 0;
        setImmediate(() => events.message({ source: peer, origin, data: { channel: 'frameforge.bridge.v1', requestId: message.requestId,
            ...(failed ? { type: 'error', error: { name: 'GenerationError', message: 'Internal hiccup', code: 'FLOW_UNKNOWN_ERROR' } }
                : { type: 'result', result: { mediaId: 'm', mimeType: 'image/png', base64: 'iVBORw0KGgo=' } }) } }));
    } };
    const context = vm.createContext({
        console: { log() {}, warn() {}, error() {} }, URL, URLSearchParams, TextEncoder, AbortController, AbortSignal,
        atob, clearTimeout, setTimeout: (fn, ms) => setTimeout(fn, ms === 5000 || ms >= 200000 ? 20000 : Math.min(2, ms || 0)).unref?.() && 0,
        setInterval() {}, crypto: { randomUUID, subtle: webcrypto.subtle },
        location: { pathname: '/project/flow/tool/tool', origin: 'https://flow.google.com' },
        document: { querySelectorAll: () => [{ src: origin + '/x', contentWindow: peer }], body: { append() {} },
            createElement: () => { const node = { style: {}, append() {}, addEventListener(name, fn) { node[name] = fn; } }; nodes.push(node); return node; } },
        window: { addEventListener: (name, fn) => { events[name] = fn; } },
        GM_getValue: (key, fallback) => values.has(key) ? values.get(key) : fallback,
        GM_setValue: (key, value) => values.set(key, value == null ? value : JSON.parse(JSON.stringify(value))), GM_deleteValue: key => values.delete(key),
        GM_xmlhttpRequest: request => setImmediate(() => request.onload({ status: 200, responseText: JSON.stringify(
            answer(request.method, request.url.replace('http://127.0.0.1:8765', ''), request.data && JSON.parse(request.data))) })),
    });
    vm.runInContext(source, context);
    events.message({ source: peer, origin, data: { channel: 'frameforge.bridge.v1', type: 'ready', imageConcurrency: 12 } });
    const keepAlive = setInterval(() => {}, 1000);
    try { await nodes.find(node => /старт/.test(node.textContent || '')).click(); } finally { clearInterval(keepAlive); }
    const screen = nodes.map(node => node.textContent).filter(Boolean).join(' | ');
    assert.equal(scenes.filter(scene => !scene.has_image).length, 0, screen);
    assert.ok(released > 0);
    assert.match(screen, /Очередь завершена/);
});
