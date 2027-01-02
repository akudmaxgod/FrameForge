import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { randomUUID, webcrypto } from 'node:crypto';
import vm from 'node:vm';

const source = readFileSync(new URL('../imagegen/static/frameforge-flow-v1.user.js', import.meta.url), 'utf8');

function loadBridge(build = 'frameforge-hosted/3.1.0') {
    const context = vm.createContext({
        console: { log() {}, warn() {}, error() {} }, URLSearchParams, TextEncoder, setTimeout, clearTimeout,
        crypto: { randomUUID, subtle: webcrypto.subtle },
        location: { pathname: '/project/flow_main', origin: 'https://flow.google.com' },
        document: { createElement: () => ({ style: {}, append() {}, addEventListener() {} }), body: { append() {} } },
        window: { addEventListener() {} }, GM_getValue: (_, fallback) => fallback, GM_xmlhttpRequest() {}, setInterval() {},
    });
    const patched = source.replace("hostedBuild='', hostPool", `hostedBuild='${build}', hostPool`);
    assert.notEqual(patched, source);
    vm.runInContext(patched, context);
    return context.FFBridgeQueue;
}
const refs = [
    { type: 'character', id: 'c1', name: 'Робб Старк', asset_id: 'a1' },
    { type: 'character', id: 'c2', name: 'Кейтилин Старк', asset_id: 'a2' },
    { type: 'location', id: 'l1', name: 'Переправа', asset_id: 'a3' }];
const known = (...ids) => Object.fromEntries(ids.map(id => ['ref:p:flow_main:' + id, 'media-' + id]));

async function draw({ loaded = {}, build, references = refs, prompt = 'Scene', fail } = {}) {
    const bridge = loadBridge(build), sent = [], sheets = [];
    const state = { projectId: 'p', flowProject: 'flow_main', done: [], refs: { ...loaded }, refAssets: {}, flowImageModel: '🍌 Nano Banana 2' };
    const result = await bridge.processBridgeItem({ scene_id: 's', position: 1, revision: 1, references, flow_prompt: prompt,
        flow_prompt_version: 'source-scene-wire/1' }, 'scenes', {
        project_id: 'p', state, save() {}, tell() {}, sleepFn: async () => {},
        api: async (_method, path) => path.endsWith('/composite-reference')
            ? { has_composite: true, count: references.length, data_url: 'data:image/png;base64,cG5n', sha256: 'sheet' } : { project_id: 'p' },
        ensureReferenceMediaIdFn: async ref => 'media-' + ref.asset_id,
        generate: async request => { sheets.push(request.source_image_asset_id); return { mediaId: 'sheet-media' }; },
        generateImageFn: async job => {
            sent.push({ ids: Array.from(job.referenceImageMediaIds), prompt: job.prompt });
            if (fail && sent.length === 1) throw Object.assign(Error('Лимит превышен'), { flow: { code: fail, remoteReply: true } });
            return { base64: 'cG5n', mediaId: 'image', mimeType: 'image/png' };
        },
        uploadSavedFn: async local => { local.job = null; local.result = null; } });
    return { result, sent, sheets, state };
}

test('three pictures already in Flow go separately, in order and with their names', async () => {
    const { sent, sheets } = await draw({ loaded: known('a1', 'a2', 'a3') });
    assert.deepEqual(sheets, []);
    assert.deepEqual(sent[0].ids, ['media-a1', 'media-a2', 'media-a3']);
    assert.match(sent[0].prompt, /^Attached pictures in order: 1 = character Робб Старк; 2 = character Кейтилин Старк; 3 = place Переправа\./);
    assert.ok(sent[0].prompt.endsWith('Scene'));
});

test('one picture to load costs no more than a sheet, two cost more', async () => {
    assert.deepEqual((await draw({ loaded: known('a1', 'a2') })).sheets, []);
    const two = await draw({ loaded: known('a1') });
    assert.equal(two.sheets.length, 1);
    assert.deepEqual(two.sent[0].ids, ['sheet-media']);
});

test('an older tool, six pictures or a full prompt keep the sheet', async () => {
    const all = known('a1', 'a2', 'a3', 'a4', 'a5', 'a6');
    assert.equal((await draw({ loaded: all, build: 'прежняя сборка' })).sheets.length, 1);
    assert.equal((await draw({ loaded: all, prompt: 'x'.repeat(3850) })).sheets.length, 1);
    const six = [...refs, ...[4, 5, 6].map(n => ({ type: 'character', id: 'c' + n, name: 'N' + n, asset_id: 'a' + n }))];
    assert.equal((await draw({ loaded: all, references: six })).sheets.length, 1);
});

test('a tool that refuses several pictures gets a sheet for the same frame', async () => {
    const { result, sent, sheets, state } = await draw({ loaded: known('a1', 'a2', 'a3'), fail: 'ERR_TOO_MANY_REFS' });
    assert.equal(result.status, 'succeeded');
    assert.equal(sheets.length, 1);
    assert.deepEqual(sent.map(job => job.ids.length), [3, 1]);
    assert.equal(state.separateRefused, true);
    assert.equal(state.failedScenes['scenes:s'], undefined);
});

test('a portrait that is ready by now is not ordered twice, a redraw is', async () => {
    for (const redraw of [false, true]) {
        const bridge = loadBridge(), asked = [], sent = [];
        const state = { projectId: 'p', flowProject: 'flow_main', done: [], refs: {}, refAssets: {}, flowImageModel: '🍌 Nano Banana 2' };
        const result = await bridge.processBridgeItem({ id: 'hero', name: 'Герой', prompt: 'Portrait', redraw }, 'characters', {
            project_id: 'p', state, save() {}, tell() {}, batchStage: 'portraits',
            api: async (_method, path, body) => {
                if (path.endsWith('/cast')) { asked.push({ ...body }); return body.only_missing ? { generation_ids: [], ready: true } : { generation_ids: ['g'] }; }
                return { project_id: 'p' };
            },
            generateImageFn: async job => { sent.push(job); return { base64: 'cG5n', mediaId: 'm', mimeType: 'image/png' }; },
            uploadSavedFn: async local => { local.job = null; local.result = null; } });
        assert.deepEqual(asked, [redraw ? { count: 1 } : { count: 1, only_missing: true }]);
        assert.equal(sent.length, redraw ? 1 : 0);
        assert.equal(result.status, redraw ? 'succeeded' : 'already_done');
        assert.equal(state.job, null);
    }
});

const start = source.indexOf('function createPaceTuner(){');
const createPaceTuner = vm.runInNewContext('(' + source.slice(start, source.indexOf('const paceTuner=')).trim() + ')');
function run(latency, replies, max = 12) {
    const tuner = createPaceTuner(), levels = [];
    for (let i = 0; i < replies; i++) {
        const level = tuner.level(max);
        if (levels.at(-1) !== level) levels.push(level);
        tuner.done(level, true, latency(level, i));
    }
    return { levels, tuner };
}

test('fewer frames at once stay when Flow draws just as many a minute', () => {
    assert.deepEqual(run(level => level * 4000, 250).levels, [12, 10, 8, 6]);
});
test('the number returns when the speed falls', () => {
    assert.deepEqual(run(() => 45000, 250).levels, [12, 10, 12]);
    assert.deepEqual(run(level => Math.max(level, 8) * 4000, 250).levels, [12, 10, 8, 6, 8]);
});
test('a slowdown at the chosen number brings the ceiling back', () => {
    const { levels } = run((level, i) => level * (i > 200 ? 9000 : 4000), 300);
    assert.deepEqual(levels.slice(0, 5), [12, 10, 8, 6, 12]);
});
test('small limits, rests and a half-empty queue are left alone', () => {
    assert.deepEqual(run(level => level * 4000, 200, 4).levels, [4]);
    const { tuner } = run(level => level * 4000, 45);
    assert.equal(tuner.level(12), 10);
    assert.equal(tuner.level(12, true), 12);
    for (let i = 0; i < 200; i++) tuner.done(10, false, 1);
    assert.equal(tuner.level(12), 10);
    assert.equal(tuner.level(8), 8);
});
