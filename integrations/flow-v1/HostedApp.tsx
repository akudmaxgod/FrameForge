import React, { useState, useEffect, useCallback, useRef } from 'react';
import { Flow } from 'flow-sdk';
import { BridgeLog, ImportedMedia, GeneratedItem } from './types';
import { Header } from './components/Header';
import { ControlPanel } from './components/ControlPanel';
import { PreviewGrid } from './components/PreviewGrid';
import { LogTerminal } from './components/LogTerminal';
const CHANNEL = 'frameforge.bridge.v1';
const HOST = 'https://flow.google.com';
const MAX_IMAGE_CONCURRENCY = 12;
const BUILD = 'frameforge-hosted/3.1.0';
const CAPABILITIES = ['scope_ack', 'image_result_status', 'image_result_batch', 'image_result_ack', 'shared_image_pool'];
const MAX_RECEIPTS = 512;
const MAX_BYTES = 64 * 1024 * 1024;
const MAX_AGE = 7 * 86400_000;
const requestKey = (scope: string, id: string) => JSON.stringify([scope, id]);

type FlowMediaApi = {
  getBase64?: (input: {mediaId:string}) => Promise<string | {base64?:string; mimeType?:string}>;
  getUrl?: (input: {mediaId:string}) => Promise<string | {url?:string}>;
  select?: (input: {filter:'image'}) => Promise<{mediaId?:string} | {mediaId?:string}[]>;
};
const mediaApi = (Flow as typeof Flow & {media?:FlowMediaApi}).media;
type ImageFile = {mediaId: string; base64: string; mimeType: string; modelDisplayName: string};
type Receipt = {status: 'running' | 'ready' | 'unavailable' | 'rejected' | 'saved'; at: number;
  size?: number; error?: {name: string; message: string; cause: any; code: string}; result?: ImageFile};

function openJournal(): Promise<IDBDatabase | null> {
  if (typeof indexedDB === 'undefined') return Promise.resolve(null);
  return new Promise(resolve => {
    const op = indexedDB.open('frameforge-bridge-results', 1);
    op.onupgradeneeded = () => {
      op.result.createObjectStore('receipts');
      op.result.createObjectStore('files');
    };
    op.onsuccess = () => resolve(op.result);
    op.onerror = op.onblocked = () => resolve(null);
  });
}

function journal(db: IDBDatabase, key: string, next?: Receipt, claim = false): Promise<Receipt | undefined> {
  return new Promise((resolve, reject) => {
    const tx = db.transaction(['receipts', 'files'], next ? 'readwrite' : 'readonly');
    const receipts = tx.objectStore('receipts'), files = tx.objectStore('files');
    let previous: Receipt | undefined;
    const get = receipts.get(key);
    get.onsuccess = () => {
      previous = get.result;
      if (!next) {
        if (previous?.status === 'ready') {
          const file = files.get(key);
          file.onsuccess = () => {
            if (previous) previous = file.result ? {...previous, result:file.result} : {...previous, status:'unavailable'};
          };
        }
        return;
      }
      if (claim && previous) return;
      const {result, ...metadata} = next;
      receipts.put({...metadata, size:(result?.base64.length || 0) * 2}, key);
      if (result) files.put(result, key);
      else if (!claim) files.delete(key);
      const records: [IDBValidKey, Receipt][] = [];
      const cursor = receipts.openCursor();
      cursor.onsuccess = () => {
        const row = cursor.result;
        if (row) {
          records.push([row.key, row.value]);
          row.continue();
          return;
        }
        let bytes = 0;
        records.sort((a, b) => b[1].at - a[1].at).forEach(([id, record], index) => {
          if (index >= MAX_RECEIPTS || record.at < Date.now() - MAX_AGE) {
            receipts.delete(id);
            files.delete(id);
          } else if (record.size) {
            bytes += record.size;
            if (bytes > MAX_BYTES) {
              receipts.put({status:'unavailable', at:record.at}, id);
              files.delete(id);
            }
          }
        });
      };
    };
    tx.oncomplete = () => resolve(previous);
    tx.onabort = tx.onerror = () => reject(tx.error);
  });
}

function previewItems(items: GeneratedItem[]) {
  let bytes = 0;
  return items.slice(0, 50).filter(item => {
    bytes += (item.base64?.length || 0) * 2;
    return bytes <= MAX_BYTES;
  });
}
/** 
 * Лимиты референсов для профилей моделей.
 * Мост использует эти значения для preflight-проверки входящих команд.
 * Обновлено: Nano Banana 2 и Lite теперь поддерживают до 5 референсов.
 */
const MODEL_LIMITS: Record<string, number> = {
  '🍌 Nano Banana Pro': 5,
  '🍌 Nano Banana 2': 5,
  '🍌 Nano Banana 2 Lite': 5
};
/**
 * Глубокий поиск медиа-данных в ответе генерации.
 */
const readMedia = (raw: any) => {
  let mediaId: string | null = null;
  let base64: string | null = null;
  let mimeType: string | null = null;
  const idKeys = ['mediaId', 'media_id', 'id', 'assetId', 'asset_id'];
  const dataKeys = ['base64', 'imageBase64', 'dataUrl', 'bytes', 'content', 'encodedData', 'data', 'videoBase64'];
  const mimeKeys = ['mimeType', 'mime_type', 'contentType', 'content_type'];
  const crawl = (obj: any, depth: number) => {
    if (depth > 4 || !obj || typeof obj !== 'object') return;
    if (Array.isArray(obj)) {
      const limit = Math.min(obj.length, 8);
      for (let i = 0; i < limit; i++) {
        crawl(obj[i], depth + 1);
        if (mediaId && base64) return;
      }
      return;
    }
    if (!mediaId) {
      for (const key of idKeys) {
        const val = obj[key];
        if (val && typeof val !== 'object' && String(val) !== '[object Object]') {
          mediaId = String(val);
          break;
        }
      }
    }
    if (!base64) {
      for (const key of dataKeys) {
        const val = obj[key];
        if (typeof val === 'string' && val.length > 0 && val !== '[object Object]') {
          if (val.includes(';base64,')) {
            const [header, body] = val.split(';base64,');
            base64 = body;
            if (!mimeType) {
              const match = header.match(/data:(.*)/);
              if (match) mimeType = match[1];
            }
          } else {
            base64 = val;
          }
          break;
        }
      }
    }
    if (!mimeType) {
      for (const key of mimeKeys) {
        const val = obj[key];
        if (typeof val === 'string') {
          mimeType = val;
          break;
        }
      }
    }
    if (mediaId && base64) return;
    const nestedKeys = Object.keys(obj);
    for (const key of nestedKeys) {
      crawl(obj[key], depth + 1);
      if (mediaId && base64) return;
    }
  };
  crawl(raw, 0);
  if (mediaId && base64 && typeof base64 === 'string' && /^[A-Za-z0-9+/]+={0,2}$/.test(base64.replace(/\s/g, ''))) {
    return {
      mediaId: String(mediaId),
      base64: String(base64),
      mimeType: String(mimeType || "image/png")
    };
  }
  const rootKeys = raw && typeof raw === 'object' ? Object.keys(raw).join(', ') : 'none';
  throw new Error(`Flow image response has no transferable bytes; keys: ${rootKeys}`);
};
function imageBytes(raw: any) {
  const media = readMedia(raw);
  const header = atob(media.base64.replace(/\s/g, '').slice(0, 24));
  if (header.startsWith('\x89PNG\r\n\x1a\n')) return {...media, mimeType:'image/png'};
  if (header.startsWith('\xff\xd8\xff')) return {...media, mimeType:'image/jpeg'};
  if (header.startsWith('RIFF') && header.slice(8,12) === 'WEBP') return {...media, mimeType:'image/webp'};
  throw new Error('Flow returned data without a recognized image header');
}

async function readImage(raw: any) {
  try {return imageBytes(raw);}
  catch (original) {
    const candidates = [raw, raw?.result, raw?.media, raw?.image, raw?.images?.[0]];
    const mediaId = candidates.map(item => item?.mediaId || item?.media_id)
      .find(id => typeof id === 'string' && id);
    if (!mediaId || typeof mediaApi?.getBase64 !== 'function') throw original;
    const file = await mediaApi.getBase64({mediaId});
    return imageBytes(typeof file === 'string' ? {base64:file, mediaId} : {...file, mediaId});
  }
}

export default function App() {
  const [status, setStatus] = useState('Ожидание моста ФФ');
  const [logs, setLogs] = useState<BridgeLog[]>([]);
  const [imported, setImported] = useState<ImportedMedia | null>(null);
  const [items, setItems] = useState<GeneratedItem[]>([]);
  const [isGenerating, setIsGenerating] = useState(false);
  const [lastError, setLastError] = useState<string | null>(null);
  
  const [manualMode, setManualMode] = useState<'image' | 'video'>('video');
  const [manualPrompt, setManualPrompt] = useState('Портрет Томаса, кинематографичное освещение, 4k');
  const [imageModel, setImageModel] = useState('🍌 Nano Banana Pro');
  const [videoModel, setVideoModel] = useState<'Veo 3.1 - Lite' | 'Omni 1.1 Flash'>('Veo 3.1 - Lite');
  
  const [activeTab, setActiveTab] = useState<'preview' | 'logs'>('preview');
  const busyRef = useRef(false);
  const projectScopeRef = useRef('');
  const galleryInstanceRef = useRef(crypto.randomUUID());
  const importedScopeRef = useRef('');
  const reportPool = useRef<(released: boolean) => void>(() => {});
  const scopedImport = useRef<ImportedMedia | null>(null);
  const selectedVideoModel = useRef(videoModel);
  selectedVideoModel.current = videoModel;
  const pairingRef = useRef<{scope: string; token: string; client: string} | null>(null);
  const receiptsRef = useRef(new Map<string, Receipt>());
  const database = useRef<Promise<IDBDatabase | null> | null>(null);
  const displayIn = (scope: string, update: () => void) => {
    if (projectScopeRef.current === scope) update();
  };
  const activeRequestsRef = useRef(new Map<string, string>());
  const requestSignaturesRef = useRef(new Map<string, string>());
  const completedMapRef = useRef(new Map<string, any>());
  const addLog = useCallback((type: BridgeLog['type'], message: string, data?: any) => {
    setLogs(prev => [{
      id: Math.random().toString(36).slice(2),
      type,
      message,
      data,
      timestamp: Date.now()
    }, ...prev].slice(0, 100));
  }, []);
  useEffect(() => {
    if (!database.current && typeof indexedDB !== 'undefined') database.current = openJournal();
    const send = (message: object) => window.top?.postMessage({channel: CHANNEL, ...message}, HOST);
    const hello = {protocolVersion: 2, build: BUILD, capabilities: CAPABILITIES, imageRecovery: true,
      imageConcurrency: MAX_IMAGE_CONCURRENCY, galleryInstance: galleryInstanceRef.current};
    const ready = () => send({type: 'ready', ...hello});
    const writeReceipt = async (key: string, receipt: Receipt) => {
      const db = database.current && await database.current;
      if (db) {
        try { await journal(db, key, receipt); }
        catch { try { await journal(db, key, {status:'unavailable', at:receipt.at}); } catch {} }
      }
      const cache = receiptsRef.current;
      cache.delete(key);
      cache.set(key, receipt);
      let bytes = 0;
      [...cache].reverse().forEach(([id, entry], index) => {
        bytes += (entry.result?.base64.length || 0) * 2;
        if (index >= MAX_RECEIPTS || entry.at < Date.now() - MAX_AGE) cache.delete(id);
        else if (entry.result && bytes > MAX_BYTES) cache.set(id, {status:'unavailable', at:entry.at});
      });
    };
    const getReceipt = async (key: string) => {
      const cached = receiptsRef.current.get(key);
      if (cached && cached.status !== 'unavailable') return cached;
      const db = database.current && await database.current;
      try { return (db && await journal(db, key)) || cached; }
      catch { return cached; }
    };
    const readStatus = async (scope: string, id: string) => {
      const key = requestKey(scope, id);
      if (activeRequestsRef.current.get(key) === 'image') return {requestId:id, status:'running'};
      const receipt = await getReceipt(key);
      if (!receipt || receipt.status === 'running' || receipt.at < Date.now() - MAX_AGE)
        return {requestId:id, status:'unavailable'};
      return {requestId:id, status:receipt.status, result:receipt.result, error:receipt.error};
    };
    const remember = (key: string, value: any) => {
      const cache = completedMapRef.current;
      cache.set(key, value);
      let bytes = 0;
      [...cache].reverse().forEach(([id, item], index) => {
        bytes += (item.base64?.length || 0) * 2;
        if (index >= 48 || bytes > MAX_BYTES) cache.delete(id);
      });
    };
    const capacity = (released: boolean) => {
      const pairing = pairingRef.current;
      if (!pairing) return;
      const [project_id, flow_project_id] = JSON.parse(pairing.scope);
      const counts = [...activeRequestsRef.current.values()];
      send({type:'pool_state', project_id, flow_project_id, clientInstance:pairing.client, scopeId:pairing.token,
        galleryInstance:galleryInstanceRef.current, imports:counts.filter(k => k === 'import').length,
        images:counts.filter(k => k === 'image').length, exclusive:busyRef.current, released});
    };
    reportPool.current = capacity;
    const handleMessage = async (event: MessageEvent) => {
      const rawMessage = event.data;
      if (event.source !== window.top || event.origin !== HOST || !rawMessage || rawMessage.channel !== CHANNEL) return;
      const m = { ...rawMessage, referenceImageMediaIds: Array.isArray(rawMessage.referenceImageMediaIds) ? [...rawMessage.referenceImageMediaIds] : rawMessage.referenceImageMediaIds };
      const incomingScope = typeof m.project_id === 'string' && m.project_id &&
        typeof m.flow_project_id === 'string' && m.flow_project_id
        ? JSON.stringify([m.project_id, m.flow_project_id]) : '';
      if (m.type === 'ping') { send({type:'pong', requestId:m.requestId, ...hello}); return; }
      const envelope = {project_id:m.project_id, flow_project_id:m.flow_project_id,
        scopeId:m.scopeId, clientInstance:m.clientInstance, galleryInstance:galleryInstanceRef.current};
      const reply = (payload: object) => send({...payload, ...envelope});
      if (m.type === 'project_scope') {
        if (!incomingScope) return;
        if (m.clientInstance) {
          if (m.galleryInstance !== galleryInstanceRef.current || !m.scopeId) return;
          pairingRef.current = {scope:incomingScope, token:m.scopeId, client:m.clientInstance};
        } else if (pairingRef.current) return;
        if (projectScopeRef.current !== incomingScope) {
          projectScopeRef.current = incomingScope;
          importedScopeRef.current = '';
          scopedImport.current = null;
          setItems([]);
          setLogs([]);
          setImported(null);
          setLastError(null);
          setStatus('Проект FrameForge подключён');
        }
        if (m.clientInstance) { reply({type:'scope_ack'}); capacity(false); }
        return;
      }
      const pairing = pairingRef.current;
      const paired = pairing && pairing.scope === incomingScope && pairing.token === m.scopeId &&
        pairing.client === m.clientInstance && m.galleryInstance === galleryInstanceRef.current;
      if (pairing ? !paired : (m.clientInstance || (incomingScope && projectScopeRef.current && incomingScope !== projectScopeRef.current))) return;
      const requestScope = incomingScope || projectScopeRef.current;
      const display = (update: () => void) => displayIn(requestScope, update);
      const validId = (id: unknown): id is string => typeof id === 'string' && id.length > 0 && id.length <= 100;
      if (m.type === 'image_result_status' || m.type === 'image_result_batch') {
        if (!validId(m.requestId) || !requestScope) return;
        const ids = m.type === 'image_result_batch' && Array.isArray(m.requestIds)
          ? [...new Set<string>(m.requestIds.filter(validId))].slice(0, 4) : [m.requestId];
        const statuses = await Promise.all(ids.map(id => readStatus(requestScope, id)));
        if (m.type === 'image_result_batch') reply({type:m.type, requestId:m.requestId, statuses});
        else if (!pairing && statuses[0].status === 'ready') reply({type:'result', requestId:m.requestId, result:statuses[0].result});
        else reply({type:m.type, ...statuses[0]});
        return;
      }
      if (m.type === 'image_result_ack') {
        if (paired && validId(m.requestId)) {
          const key = requestKey(requestScope, m.requestId);
          const receipt = await getReceipt(key);
          if (receipt?.status !== 'running')
            await writeReceipt(key, {status:'saved', at:Date.now()});
          reply({type:'image_ack_saved', requestId:m.requestId});
        }
        return;
      }
      const key = requestKey(requestScope, m.requestId);
      if (['generate', 'import_source_image', 'scene_video', 'scene_video_start'].includes(m.type)) {
        if (!validId(m.requestId)) return;
        const signature = JSON.stringify([m.type, m.kind, m.id, m.scene_id, m.prompt, m.aspectRatio, m.modelDisplayName, m.referenceImageMediaIds, m.source_image_asset_id, m.source_image_sha256]);
        const signatureCache = requestSignaturesRef.current;
        const previous = signatureCache.get(key);
        if (previous && previous !== signature) {
          reply({type:'error', requestId:m.requestId, error:'Request ID belongs to another job', code:'FLOW_REQUEST_CONFLICT'});
          return;
        }
        if (activeRequestsRef.current.has(key)) return;
        signatureCache.set(key, signature);
        if (signatureCache.size > MAX_RECEIPTS) {
          for (const id of signatureCache.keys()) {
            if (!activeRequestsRef.current.has(id)) { signatureCache.delete(id); break; }
          }
        }
        display(() => addLog('in', m.type + ' [' + m.requestId + ']'));
      }
      if (m.type === 'import_source_image') {
        const cached = completedMapRef.current.get(key);
        if (cached) {
          reply({ ...cached, type: 'source_image_imported', requestId: m.requestId });
          return;
        }
        if (busyRef.current || activeRequestsRef.current.size >= MAX_IMAGE_CONCURRENCY) {
          reply({ type: 'error', requestId: m.requestId, error: 'Инструмент занят', code: 'FLOW_BUSY' });
          return;
        }
        if (!m.imageDataUrl) {
          display(() => addLog('error', 'Import failed: Missing imageDataUrl'));
          reply({ type: 'error', requestId: m.requestId, error: 'Отсутствует imageDataUrl' });
          return;
        }
        activeRequestsRef.current.set(key, 'import');
        setIsGenerating(true);
        capacity(false);
        display(() => {
          setStatus(`Импорт кадра ${m.scene_id}...`);
          setLastError(null);
        });
        try {
          const base64 = m.imageDataUrl.split(',')[1] || m.imageDataUrl;
          const uploadRes = await Flow.upload({
            base64,
            mimeType: 'image/png',
            name: `FF_Scene_${m.scene_id || 'imported'}`
          });
          if (!uploadRes.mediaId) throw new Error('Flow import has no mediaId');
          const impInfo: ImportedMedia = {
            sceneId: m.scene_id,
            revision: m.scene_revision || 1,
            assetId: m.source_image_asset_id,
            sha256: m.source_image_sha256,
            mediaId: uploadRes.mediaId,
            imageDataUrl: m.imageDataUrl
          };
          display(() => {
            importedScopeRef.current = requestScope;
            scopedImport.current = impInfo;
            setImported(impInfo);
            setStatus(`✅ Кадра ${m.scene_id} зафиксирован`);
            addLog('info', `Scene ${m.scene_id} imported. Media ID: ${uploadRes.mediaId}`);
          });
          remember(key, { scene_id: m.scene_id, scene_revision: m.scene_revision, source_image_asset_id: m.source_image_asset_id, source_image_sha256: m.source_image_sha256, mediaId: uploadRes.mediaId, mimeType: 'image/png' });
          reply({
            type: 'source_image_imported',
            requestId: m.requestId,
            scene_id: m.scene_id,
            scene_revision: m.scene_revision,
            source_image_asset_id: m.source_image_asset_id,
            source_image_sha256: m.source_image_sha256,
            mediaId: uploadRes.mediaId,
            mimeType: 'image/png'
          });
        } catch (err: any) {
          const errStr = err.message || String(err);
          display(() => { addLog('error', `Import error: ${errStr}`); setLastError(errStr); });
          reply({ type: 'error', requestId: m.requestId, error: errStr });
          display(() => setStatus('Ошибка импорта: ' + errStr));
        } finally {
          activeRequestsRef.current.delete(key);
          setIsGenerating(activeRequestsRef.current.size > 0 || busyRef.current);
          capacity(true);
        }
        return;
      }
      if (m.type === 'scene_card_upsert') {
        reply({
          type: 'scene_card_ready',
          requestId: m.requestId,
          scene_id: m.scene_id || m.id,
          revision: m.revision || m.scene_revision,
          mediaId: m.mediaId || null
        });
        return;
      }
      const isVideo = ['scene_video', 'scene_video_start'].includes(m.type) || (m.type === 'generate' && m.kind === 'scene_video');
      const isImage = m.type === 'generate' && m.kind !== 'scene_video';
      if (!isVideo && !isImage) return;
      if (typeof m.requestId !== 'string') return;
      if (completedMapRef.current.has(key)) {
        const cached = completedMapRef.current.get(key);
        reply({ type: isVideo ? 'scene_video_result' : 'result', requestId: m.requestId, result: cached });
        display(() => addLog('info', `Served cached result for ${m.requestId}`));
        return;
      }
      if (busyRef.current || activeRequestsRef.current.size >= MAX_IMAGE_CONCURRENCY || (isVideo && activeRequestsRef.current.size > 0)) {
        reply({ type: 'error', requestId: m.requestId, error: 'Инструмент занят', code: 'FLOW_BUSY' });
        return;
      }
      if (isVideo) busyRef.current = true;
      activeRequestsRef.current.set(key, isVideo ? 'video' : 'image');
      capacity(false);
      setIsGenerating(true);
      try {
        if (isImage) {
          const running: Receipt = {status:'running', at:Date.now()};
          const db = database.current && await database.current;
          const existing = receiptsRef.current.get(key) || (db ? await journal(db, key, running, true) : undefined);
          if (existing) {
            if (existing.status === 'ready') {
              const receipt = existing.result ? existing : await getReceipt(key);
              if (receipt?.result) reply({type:'result', requestId:m.requestId, result:receipt.result});
              else reply({type:'image_result_status', requestId:m.requestId, status:'unavailable'});
            } else if (existing.status === 'rejected') {
              reply({type:'error', requestId:m.requestId, error:existing.error});
            } else reply({type:'image_result_status', requestId:m.requestId,
              status:existing.status === 'running' ? 'unavailable' : existing.status});
            return;
          }
          receiptsRef.current.set(key, running);
        }
        if (isVideo) {
          const sceneId = m.scene_id || m.id;
          const firstFrameId = m.firstFrameImageMediaId || m.referenceImageMediaIds?.[0] || (importedScopeRef.current === requestScope ? scopedImport.current?.mediaId : null);
          if (!firstFrameId) {
            throw new Error('T2V запрещён: отсутствует firstFrameImageMediaId');
          }
          const modelToUse = m.modelDisplayName || selectedVideoModel.current;
          const isOmni = modelToUse === 'Omni 1.1 Flash';
          display(() => setStatus(`Генерация видео (${modelToUse})...`));
          reply({ type: 'scene_video_progress', requestId: m.requestId, scene_id: sceneId, status: 'generating_veo' });
          const videoRes = readMedia(await Flow.generate.video({
            prompt: m.prompt,
            modelDisplayName: modelToUse,
            aspectRatio: (m.aspectRatio === '16:9' || m.aspectRatio === '9:16') ? m.aspectRatio : '16:9',
            firstFrameImageMediaId: firstFrameId,
            ...(isOmni ? { durationSeconds: m.duration_seconds || 8, resolution: '720p' } : { resolution: '720p' })
          } as any));
          const mediaData = {
            mediaId: videoRes.mediaId,
            base64: videoRes.base64,
            mimeType: videoRes.mimeType,
            scene_id: sceneId,
            scene_revision: m.scene_revision,
            source_image_asset_id: m.source_image_asset_id,
            source_image_sha256: m.source_image_sha256,
            idempotency_key: m.idempotency_key
          };
          remember(key, mediaData);
          display(() => setItems(prev => previewItems([{
            id: m.requestId,
            type: 'video',
            base64: videoRes.base64,
            mimeType: videoRes.mimeType,
            mediaId: videoRes.mediaId,
            sceneId: sceneId,
            prompt: m.prompt,
            title: `Сцена ${sceneId?.slice(0, 8)}`,
            timestamp: Date.now()
          }, ...prev])));
          reply({
            type: 'scene_video_result',
            requestId: m.requestId,
            scene_id: sceneId,
            scene_revision: m.scene_revision,
            source_image_asset_id: m.source_image_asset_id,
            source_image_sha256: m.source_image_sha256,
            idempotency_key: m.idempotency_key,
            flow_media_id: videoRes.mediaId,
            base64: videoRes.base64,
            mimeType: videoRes.mimeType
          });
          display(() => setStatus(`✅ Видео ${sceneId} передано в FF`));
        } else {
          const targetKind = m.kind || 'image';
          display(() => setStatus(`Генерация ${targetKind}...`));
          
          /**
           * Инкапсулированный запрос генерации изображения с проверками.
           */
          const imageRequest = async (selectedModel: string) => {
            const rawRefs = m.referenceImageMediaIds || [];
            const uniqueRefs = Array.from(new Set(rawRefs.filter((id: any) => typeof id === 'string' && id.trim() !== '')));
            
            if (!MODEL_LIMITS[selectedModel]) {
              const err = new Error(`Модель ${selectedModel} не поддерживается.`);
              (err as any).name = 'PreflightError';
              (err as any).code = 'ERR_UNSUPPORTED_MODEL';
              (err as any).cause = 'VALIDATION';
              throw err;
            }
            const limit = MODEL_LIMITS[selectedModel];
            if (uniqueRefs.length > limit) {
              const err = new Error(`Лимит превышен: модель ${selectedModel} поддерживает до ${limit} уникальных ссылок.`);
              (err as any).name = 'PreflightError';
              (err as any).code = 'ERR_TOO_MANY_REFS';
              (err as any).cause = 'VALIDATION';
              throw err;
            }
            display(() => addLog('info', 'IMAGE_STAGE sdk_call', { model: selectedModel, refs: uniqueRefs.length }));
            
            const raw = await Flow.generate.image({
              prompt: m.prompt,
              aspectRatio: m.aspectRatio || (['characters', 'props'].includes(targetKind) ? '1:1' : '16:9'),
              modelDisplayName: selectedModel,
              ...(uniqueRefs.length ? { referenceImageMediaIds: uniqueRefs } : {})
            });
            
            const media = await readImage(raw);
            return { ...media, modelDisplayName: selectedModel };
          };
          let imgRes;
          const initialModel = m.modelDisplayName || '🍌 Nano Banana 2';
          
          try {
            imgRes = await imageRequest(initialModel);
          } catch (e: any) {
            // Если ошибка ERR_GEN_FAILED и мы просили Pro — пробуем fallback на Banana 2
            if ((e.code === 'ERR_GEN_FAILED' || e.message?.includes('ERR_GEN_FAILED')) && initialModel === '🍌 Nano Banana Pro') {
              display(() => addLog('info', 'IMAGE_STAGE image_model_fallback'));
              imgRes = await imageRequest('🍌 Nano Banana 2');
            } else {
              throw e;
            }
          }
          const mediaData = { 
            mediaId: imgRes.mediaId, 
            base64: imgRes.base64, 
            mimeType: imgRes.mimeType,
            modelDisplayName: imgRes.modelDisplayName 
          };
          
          await writeReceipt(key, {status:'ready', at:Date.now(), result:mediaData});
          display(() => setItems(prev => previewItems([{
            id: m.requestId,
            type: 'image',
            mediaId: imgRes.mediaId,
            base64: imgRes.base64,
            mimeType: imgRes.mimeType,
            prompt: m.prompt,
            title: targetKind.toUpperCase(),
            timestamp: Date.now()
          }, ...prev])));
          reply({ type: 'result', requestId: m.requestId, result: mediaData });
          display(() => setStatus(`✅ ${targetKind} готово`));
        }
      } catch (e: any) {
        const structuredError = {
          name: e.name || 'GenerationError',
          message: e.message || String(e),
          cause: e.cause || 'INTERNAL',
          code: e.code || 'FLOW_UNKNOWN_ERROR'
        };
        if (isImage) {
          const rejected = /^(?:ERR_UNSUPPORTED_MODEL|ERR_TOO_MANY_REFS|ERR_GEN_FAILED|PUBLIC_ERROR_[A-Z_]*POLICY[A-Z_]*|POLICY_VIOLATION|SAFETY|INVALID_ARGUMENT)$/.test(structuredError.code);
          await writeReceipt(key, rejected ? {status:'rejected', at:Date.now(), error:structuredError}
            : {status:'unavailable', at:Date.now()});
        }
        display(() => { addLog('error', `Generation failed: ${structuredError.message}`, structuredError); setLastError(structuredError.message); });
        reply({ type: 'error', requestId: m.requestId, error: structuredError });
        if (isVideo) {
          reply({ type: 'scene_video_error', requestId: m.requestId, scene_id: m.scene_id, error: structuredError });
        }
        display(() => setStatus('Ошибка: ' + structuredError.message));
      } finally {
        activeRequestsRef.current.delete(key);
        if (isVideo) busyRef.current = false;
        setIsGenerating(activeRequestsRef.current.size > 0 || busyRef.current);
        capacity(true);
      }
    };
    window.addEventListener('message', handleMessage);
    ready();
    const timer = setInterval(ready, 2000);
    return () => {
      clearInterval(timer);
      window.removeEventListener('message', handleMessage);
    };
  }, [addLog]);
  const chooseSource = async () => {
    const scope = projectScopeRef.current;
    if (!scope || typeof mediaApi?.select !== 'function') return;
    try {
      const value = await mediaApi.select({filter:'image'});
      const mediaId = (Array.isArray(value) ? value[0] : value)?.mediaId;
      if (!mediaId || projectScopeRef.current !== scope) return;
      const media = await mediaApi.getUrl?.({mediaId});
      const url = typeof media === 'string' ? media : media?.url;
      if (projectScopeRef.current !== scope) return;
      const source: ImportedMedia = {mediaId, sceneId:'', revision:1, imageDataUrl:url || ''};
      importedScopeRef.current = scope;
      scopedImport.current = source;
      setImported(source);
    } catch (error: any) {
      displayIn(scope, () => setLastError(error.message || String(error)));
    }
  };
  const handleManualGenerate = async () => {
    if (!projectScopeRef.current || isGenerating || busyRef.current || activeRequestsRef.current.size || !manualPrompt.trim()) return;
    const scopeAtStart = projectScopeRef.current;
    const display = (update: () => void) => displayIn(scopeAtStart, update);
    busyRef.current = true;
    reportPool.current(false);
    setIsGenerating(true);
    setLastError(null);
    setStatus(`Ручная генерация (${manualMode})...`);
    try {
      if (manualMode === 'image') {
        const res = readMedia(await Flow.generate.image({
          prompt: manualPrompt,
          aspectRatio: '16:9',
          modelDisplayName: imageModel
        }));
        display(() => setItems(prev => previewItems([{
          id: `manual_${Date.now()}`,
          type: 'image',
          mediaId: res.mediaId,
          base64: res.base64,
          mimeType: res.mimeType,
          prompt: manualPrompt,
          title: 'Ручное фото',
          timestamp: Date.now()
        }, ...prev])));
        display(() => setStatus('✅ Фото создано'));
      } else {
        const isOmni = videoModel === 'Omni 1.1 Flash';
        const res = readMedia(await Flow.generate.video({
          prompt: manualPrompt,
          modelDisplayName: videoModel,
          aspectRatio: '16:9',
          firstFrameImageMediaId: importedScopeRef.current === scopeAtStart ? imported?.mediaId : undefined,
          ...(isOmni ? { durationSeconds: 8, resolution: '720p' } : { resolution: '720p' })
        } as any));
        display(() => setItems(prev => previewItems([{
          id: `manual_${Date.now()}`,
          type: 'video',
          mediaId: res.mediaId,
          base64: res.base64,
          mimeType: res.mimeType,
          sceneId: imported?.sceneId,
          prompt: manualPrompt,
          title: 'Ручное видео',
          timestamp: Date.now()
        }, ...prev])));
        display(() => setStatus('✅ Видео создано'));
      }
    } catch (err: any) {
      display(() => { setLastError(err.message || String(err)); setStatus('Ошибка: ' + (err.message || String(err))); });
    } finally {
      busyRef.current = false;
      reportPool.current(true);
      setIsGenerating(activeRequestsRef.current.size > 0);
    }
  };
  return (
    <div className="flex flex-col h-full bg-[#0a0a0c] text-slate-100 font-sans selection:bg-cyan-500/30 overflow-hidden">
      <Header status={status} isGenerating={isGenerating} />
      
      <div className="flex flex-1 min-h-0 flex-col overflow-auto md:flex-row">
        <div className="flex shrink-0 flex-col">
          {typeof mediaApi?.select === 'function' && (
            <button type="button" onClick={chooseSource} className="mx-4 mt-2 self-start">
              Выбрать исходный кадр в Flow
            </button>
          )}
        <ControlPanel 
          imported={imported} 
          videoModel={videoModel} 
          setVideoModel={setVideoModel} 
          imageModel={imageModel}
          setImageModel={setImageModel}
          isGenerating={isGenerating}
          manualMode={manualMode}
          setManualMode={setManualMode}
          manualPrompt={manualPrompt}
          setManualPrompt={setManualPrompt}
          onGenerate={handleManualGenerate}
          lastError={lastError}
        />
        </div>
        <main className="flex flex-1 min-w-0 min-h-48 flex-col relative bg-[#0f0f12]">
          <div className="flex border-b border-white/5 bg-black/20 p-1 m-4 mt-0 self-start rounded-xl">
            <button 
              onClick={() => setActiveTab('preview')}
              className={`px-6 py-2 rounded-lg text-xs font-bold uppercase tracking-wider transition-all ${activeTab === 'preview' ? 'bg-white/10 text-cyan-400 shadow-sm' : 'text-slate-500 hover:text-slate-300'}`}
            >
              Галерея Вывода ({items.length})
            </button>
            <button 
              onClick={() => setActiveTab('logs')}
              className={`px-6 py-2 rounded-lg text-xs font-bold uppercase tracking-wider transition-all ${activeTab === 'logs' ? 'bg-white/10 text-cyan-400 shadow-sm' : 'text-slate-500 hover:text-slate-300'}`}
            >
              Протокол Bridge ({logs.length})
            </button>
          </div>
          <div className="flex-1 min-h-0 overflow-y-auto p-3 sm:p-6 pt-0">
            {activeTab === 'preview' ? (
              <PreviewGrid items={items} />
            ) : (
              <><small className="text-slate-400">{BUILD}</small><LogTerminal logs={logs} /></>
            )}
          </div>
        </main>
      </div>
    </div>
  );
}