import {setIconLabel} from './mirage-ui-icons.mjs?v=1';
// FrameForge Material Search & Non-Destructive Overlay UI Component
import {mountStockSearch} from './media-library-panel.mjs?v=mirage-icons';

function node(tag, text, className) {
  const el = document.createElement(tag);
  if (text !== undefined && text !== null) el.textContent = text;
  if (className) el.className = className;
  return el;
}

function button(text, onClick, className = 'btn-sm') {
  const b = setIconLabel(node('button', undefined, className), text);
  b.type = 'button';
  if (onClick) b.onclick = (e) => { e.preventDefault(); onClick(); };
  return b;
}

function openExternal(value) {
  let url;
  try { url = new URL(value); } catch { return; }
  if (['https:', 'http:'].includes(url.protocol) && !url.username && !url.password) {
    window.open(url.href, '_blank', 'noopener,noreferrer');
  }
}

export function mountMaterialSearchButton(toolbar, { projectId, api: appApi, notice, beforeOpen, onDocumentChanged, getSelectedClip, onManualAdd, prepareTimeline }) {
  const api = (path, body, method = 'GET') => {
    const route = path.replace(/^\/api/, '');
    if (method === 'POST') return appApi(route, body || {});
    return appApi(route);
  };

  const search = button('🔍 Найти материалы', async () => {
    try {
      await beforeOpen?.();
      await openMaterialSearchModal({ projectId, api, notice, onDocumentChanged, getSelectedClip, onManualAdd,
        autoStart:true, initialTab:'scenario', prepareTimeline });
    } catch (e) {
      notice(e.message, true);
    }
  }, 'montage-btn montage-btn-accent');
  toolbar.append(search);
  return search;
}

export async function openMaterialSearchModal({ projectId, api, notice, onDocumentChanged, getSelectedClip, onManualAdd, autoStart=false, initialTab='browse', prepareTimeline }) {
  const existing = document.querySelector('.material-search-overlay');
  if (existing) existing.dispatchEvent(new Event('close-material-search'));

  // Load CSS if not already present
  if (!document.querySelector('link[href*="material-search.css"]')) {
    const link = document.createElement('link');
    link.rel = 'stylesheet';
    link.href = '/static/material-search.css?v=envato-1';
    document.head.append(link);
  }

  const overlay = node('div', null, 'material-search-overlay');
  const modal = node('div', null, 'material-search-modal');
  overlay.append(modal);

  // Header
  const header = node('div', null, 'material-search-header');
  const title = node('h3', 'Найти материалы', 'material-search-title');
  const actionsWrap = node('div', null, 'material-search-header-actions');

  const creditsBtn = button('📜 Титры и права', async () => {
    try {
      const res = await api(`/projects/${projectId}/material-search/credits`);
      openCreditsModal(res.credits || 'Нет зарегистрированных источников.');
    } catch (e) {
      notice(e.message, true);
    }
  }, 'btn-sm');

  const closeBtn = node('button', '✕', 'material-search-close');
  closeBtn.onclick = closeModal;
  actionsWrap.append(creditsBtn, closeBtn);
  header.append(title, actionsWrap);

  // Tabs Navigation
  const tabsBar = node('div', null, 'material-search-tabs');
  const pixabayTabBtn = button('Pixabay', () => selectTab('pixabay'), 'material-search-tab');
  const browseTabBtn = node('button', '🌐 Интернет-картинки', 'material-search-tab');
  const scenarioTabBtn = node('button', '📋 По сценарию', 'material-search-tab');
  tabsBar.append(pixabayTabBtn, browseTabBtn, scenarioTabBtn);

  const body = node('div', null, 'material-search-body');
  modal.append(header, tabsBar, body);
  document.body.append(overlay);

  // Close on Escape or click outside
  let closed=false, pollTimer=null;
  function closeModal(){
    closed=true;
    clearTimeout(pollTimer);
    overlay.remove();
    document.removeEventListener('keydown', escHandler);
  }
  const escHandler=e=>{if(e.key==='Escape')closeModal();};
  document.addEventListener('keydown',escHandler);
  overlay.addEventListener('close-material-search',closeModal);
  overlay.onclick=e=>{if(e.target===overlay)closeModal();};

  const stockPanel = node('div', null, 'material-stock-panel');
  const stockInput = mountStockSearch(stockPanel, {projectId, notice, onManualAdd, onAdded:closeModal,
    api:(path,options)=>api(path,options?.body,options?.method)});
  const browsePanel = node('div', null, 'material-browse-panel');
  const scenarioPanel = node('div', null, 'material-scenario-panel');
  const tabs = {pixabay:[pixabayTabBtn,stockPanel],browse:[browseTabBtn,browsePanel],
    scenario:[scenarioTabBtn,scenarioPanel]};
  body.append(stockPanel, browsePanel, scenarioPanel);
  selectTab(initialTab);
  function selectTab(name) {
    for (const [key,[tab,panel]] of Object.entries(tabs)) {
      tab.classList.toggle('active', key === name);
      tab.setAttribute('aria-pressed', String(key === name));
      panel.hidden = key !== name;
    }
    if (name === 'pixabay') stockInput.focus();
  }
  browseTabBtn.onclick = () => selectTab('browse');

  // State
  let providersData = [];
  try {
    const pRes = await api('/material-search/providers');
    providersData = pRes.providers || pRes || [];
  } catch {
    providersData = [
      { provider_id: 'commons', name: 'Wikimedia Commons', capabilities: { photo: true, video: true } },
      { provider_id: 'pixabay', name: 'Pixabay', capabilities: { photo: true, video: true } },
      { provider_id: 'local_library', name: 'Медиатека проекта', capabilities: { photo: true, video: true } }
    ];
  }

  let currentPlan = null;
  let activeJobId = null;

  let autoOpened = false;
  scenarioTabBtn.onclick = async () => {
    selectTab('scenario');
    if (autoStart) {
      if (!autoOpened) {
        autoOpened = true;
        void runAuto(true);
      }
      return;
    }
    if (!currentPlan) {
      try {
        const saved = await api(`/projects/${projectId}/material-search/pixabay-latest`);
        if (saved.plan && !currentPlan) {
          currentPlan = saved.plan;
          renderPlanSection();
          if (saved.job) { activeJobId = saved.job.id; startJobPolling(activeJobId); }
        }
      } catch (e) { notice(e.message, true); }
    }
  };

  // --- TAB 1: MANUAL IMAGE SEARCH AND IMPORT ---
  const searchBar = node('div', null, 'material-browse-search-bar');
  const browseInput = node('input', null, 'material-browse-input');
  browseInput.type = 'text';
  browseInput.maxLength = 400;
  browseInput.setAttribute('aria-label', 'Запрос для поиска картинок');
  browseInput.placeholder = 'Например: Castle Ward Winterfell';
  const sceneQuery = () => String(getSelectedClip?.()?.search_text || getSelectedClip?.()?.quote || '')
    .replace(/\s+/g, ' ').trim().slice(0, 240).trim();
  browseInput.value = sceneQuery();

  const findBtn = button('🔍 Найти', () => doBrowseSearch(), 'btn-sm primary');
  const browserBtn = button('Открыть поиск в браузере', () => {
    const query = browseInput.value.trim() || sceneQuery();
    if (!query) {
      notice('Введите запрос или выберите сцену в монтаже.', true);
      return;
    }
    const url = new URL('https://www.google.com/search');
    url.search = new URLSearchParams({ tbm: 'isch', q: query }).toString();
    openExternal(url.href);
  });
  searchBar.append(browseInput, findBtn, browserBtn);
  browseInput.onkeydown = (e) => { if (e.key === 'Enter') doBrowseSearch(); };

  // Context Filters Row
  const filtersRow = node('div', null, 'material-browse-filters-row');
  const providerSelect = node('select', null, 'material-search-select');
  providerSelect.setAttribute('aria-label', 'Источник картинок');
  providerSelect.append(
    new Option('Wikimedia Commons', 'commons'),
    new Option('Openverse', 'openverse'),
    new Option('SearXNG (локальный сервис)', 'searxng')
  );
  filtersRow.append(node('span', 'Источник:'), providerSelect);

  const contextFilters = node('span', null, 'material-browse-context-filters');

  // Universe
  contextFilters.append(node('span', 'Вселенная:'));
  const bUniverse = node('select', null, 'material-search-select');
  bUniverse.append(
    new Option('Вселенная (любая)', ''),
    new Option('🐉 Игра престолов (Game of Thrones)', 'game_of_thrones'),
    new Option('⚔️ Ведьмак (The Witcher)', 'witcher'),
    new Option('💍 Властелин колец (Lord of the Rings)', 'lord_of_the_rings'),
    new Option('⚡ Гарри Поттер (Harry Potter)', 'harry_potter'),
    new Option('🛡️ Marvel Cinematic Universe', 'mcu'),
    new Option('🌌 Звёздные войны (Star Wars)', 'star_wars'),
    new Option('🌿 Природа и география', 'nature_geography')
  );
  contextFilters.append(bUniverse);

  // Adaptation
  contextFilters.append(node('span', 'Вариант:'));
  const bAdaptation = node('select', null, 'material-search-select');
  bAdaptation.append(
    new Option('Любой', 'any'),
    new Option('Сериал', 'series'),
    new Option('Фильм', 'movie'),
    new Option('Книга', 'book'),
    new Option('Игра', 'game')
  );
  contextFilters.append(bAdaptation);

  // Image Type
  contextFilters.append(node('span', 'Тип:'));
  const bType = node('select', null, 'material-search-select');
  bType.append(
    new Option('Любое', 'any'),
    new Option('Кадры / промо', 'still'),
    new Option('Иллюстрации / арт', 'illustration'),
    new Option('Карты', 'map')
  );
  contextFilters.append(bType);
  filtersRow.append(contextFilters);
  const commercial = node('input');
  commercial.type = 'checkbox';
  commercial.checked = true;
  const licenseFilter = node('label', null, 'material-browse-context-filters');
  licenseFilter.append(commercial, 'Лицензия допускает коммерческое использование и изменения');
  filtersRow.append(licenseFilter);
  function updateProviderFilters() {
    contextFilters.hidden = providerSelect.value !== 'searxng';
    licenseFilter.hidden = providerSelect.value !== 'openverse';
  }
  providerSelect.onchange = updateProviderFilters;
  updateProviderFilters();

  // Orientation
  filtersRow.append(node('span', 'Формат:'));
  const bOrient = node('select', null, 'material-search-select');
  bOrient.append(
    new Option('Любой', ''),
    new Option('Горизонтальные', 'horizontal'),
    new Option('Вертикальные', 'vertical')
  );
  filtersRow.append(bOrient);

  browsePanel.append(node('p','Commons и Openverse ищут в открытых каталогах. Перед использованием проверяйте лицензию на странице источника.','material-search-label'));
  const browseStatus=node('div','Введите запрос и нажмите «Найти».','material-search-label');browseStatus.setAttribute('role','status');browseStatus.style.cssText='padding:12px;white-space:pre-wrap;';
  browsePanel.append(browseStatus);
  const browseGrid = node('div', null, 'material-browse-grid');
  const importRow = node('div', null, 'material-browse-search-bar');
  const linkInput = node('input', null, 'material-browse-input');
  linkInput.type = 'url';
  linkInput.placeholder = 'Прямая HTTPS-ссылка на JPG, PNG или WebP';
  linkInput.setAttribute('aria-label', 'Ссылка на изображение');
  linkInput.maxLength = 8192;
  const fileInput = node('input');
  fileInput.type = 'file';
  fileInput.accept = '.jpg,.jpeg,.png,.webp,.bmp';
  fileInput.hidden = true;
  const importStatus = node('div', null, 'material-search-label');
  importStatus.setAttribute('role', 'status');

  async function importImage(path, payload) {
    importLinkBtn.disabled = importFileBtn.disabled = true;
    importStatus.textContent = 'Импорт изображения…';
    try {
      const result = await api(`/projects/${projectId}/${path}`, payload, 'POST');
      const item = result.item || result;
      importStatus.textContent = 'Изображение добавлено в медиатеку. ';
      if (onManualAdd && getSelectedClip?.()?.clip_id) {
        const applyImported = button('На выбранный кадр', async () => {
          if (!getSelectedClip?.()?.clip_id) {
            notice('Выберите исходную сцену в монтаже.', true);
            return;
          }
          applyImported.disabled = true;
          try {
            await onManualAdd(item);
            overlay.remove();
          } catch (error) {
            notice(error.message, true);
            applyImported.disabled = false;
          }
        });
        importStatus.append(applyImported);
      }
    } catch (error) {
      importStatus.textContent = error.message;
    } finally {
      importLinkBtn.disabled = importFileBtn.disabled = false;
    }
  }

  const importLinkBtn = button('Импорт по ссылке', () => {
    if (!linkInput.value.trim()) {
      importStatus.textContent = 'Вставьте прямую ссылку на файл изображения.';
      return;
    }
    return importImage('material-search/image-link', { url: linkInput.value.trim() });
  });
  const importFileBtn = button('Выбрать файл…', () => fileInput.click());
  fileInput.onchange = async () => {
    const file = fileInput.files?.[0];
    fileInput.value = '';
    if (file) await importImage('edit/media-library/upload', file);
  };
  importRow.append(linkInput, importLinkBtn, importFileBtn, fileInput);
  browsePanel.append(searchBar, filtersRow, importRow, importStatus, browseGrid);

  async function doBrowseSearch() {
    if (findBtn.disabled) return;
    const q = browseInput.value.trim();
    if (!q) {
      notice('Введите поисковый запрос.', true);
      return;
    }
    findBtn.disabled = true;
    browseStatus.textContent='Ищу картинки…';browseStatus.style.color='';
    findBtn.textContent = 'Поиск…';
    browseGrid.innerHTML = '';
    const loadingCard = node('div', 'Выполняется поиск изображений…', 'material-search-loading');
    browseGrid.append(loadingCard);

    try {
      const res = await api(`/projects/${projectId}/material-search/browse`, {
        query: q,
        provider: providerSelect.value,
        universe_id: bUniverse.value || null,
        adaptation: bAdaptation.value,
        image_type: bType.value,
        filters: {
          orientation: bOrient.value || null,
          commercial: commercial.checked
        }
      }, 'POST');

      browseStatus.textContent=`Найдено: ${(res.results||[]).length}. Запрос: ${res.query||q}`;
      browseGrid.innerHTML = '';

      const items = res.results || [];
      if (!items.length) {
        browseGrid.append(node('div', res.engines_unavailable ? 'Поисковые источники SearXNG временно недоступны. Попробуйте позже.' : 'Ничего не найдено по данному запросу.', 'material-search-empty'));
        return;
      }

      for (const item of items) {
        const card = node('div', null, 'material-browse-card');

        // Thumb wrap
        const thumbWrap = node('div', null, 'material-browse-thumb-wrap');
        const img = node('img', null, 'material-browse-thumb loading');
        img.alt = item.title;
        img.loading = 'lazy';
        img.src = `/api/projects/${projectId}/material-search/browse/${res.session_id}/items/${item.id}/preview`;
        img.onload = () => img.classList.remove('loading');
        img.onerror = () => {
          img.classList.remove('loading');
          img.alt = 'Превью недоступно';
        };

        const resPill = node('span', `${item.width || '?'}x${item.height || '?'}`, 'material-browse-res-pill');
        thumbWrap.append(img, resPill);
        card.append(thumbWrap);

        // Meta
        const meta = node('div', null, 'material-browse-meta');
        meta.append(node('div', item.title, 'material-browse-card-title'));
        meta.append(node('div', `🌐 ${item.author || item.source_page_url}`, 'material-browse-card-source'));
        const license = item.rights_status === 'recorded_license' ? item.license_name : 'Права не установлены';
        meta.append(node('div', license, 'material-browse-card-source'));
        card.append(meta);

        // Actions
        const actions = node('div', null, 'material-browse-actions');

        const applyBtn = button('🎬 На выбранный кадр', async () => {
          try {
            applyBtn.disabled = true;
            applyBtn.textContent = 'Применение…';
            const aRes = await api(`/projects/${projectId}/material-search/browse/${res.session_id}/items/${item.id}/apply`, getSelectedClip?.() || {}, 'POST');
            notice('Изображение успешно наложено поверх сцены монтажа!', false);
            await onDocumentChanged?.(aRes.document, aRes.revision, aRes.sources);
            overlay.remove();
          } catch (e) {
            notice(e.message, true);
          } finally {
            applyBtn.disabled = false;
            applyBtn.textContent = '🎬 На выбранный кадр';
          }
        }, 'btn-sm primary');

        const importBtn = button('📥 В медиатеку', async () => {
          try {
            importBtn.disabled = true;
            await api(`/projects/${projectId}/material-search/browse/${res.session_id}/items/${item.id}/import`, {}, 'POST');
            notice('Изображение добавлено в медиатеку проекта.', false);
            importBtn.textContent = '✓ В медиатеке';
          } catch (e) {
            notice(e.message, true);
            importBtn.disabled = false;
          }
        }, 'btn-sm');

        const srcBtn = button('🔗 Источник', () => {
          openExternal(item.source_page_url);
        }, 'btn-sm');
        srcBtn.disabled = !item.source_page_url;

        const verifyBtn=button('Проверить соответствие',async()=>{
          const quote=getSelectedClip?.()?.quote;
          if(!quote){notice('Выберите сцену с цитатой сценария для проверки.',true);return;}
          verifyBtn.disabled=true;
          try{const checked=await api(`/projects/${projectId}/material-search/browse/${res.session_id}/items/${item.id}/verify`,{quote},'POST');const verdict=checked.verification||{};notice(`${verdict.status_label||verdict.semantic_status||'нужна проверка'}: ${verdict.reason||''}. ${verdict.identity_reason||''}`);}
          catch(e){notice(e.message,true);}finally{verifyBtn.disabled=false;}
        },'btn-sm');
        actions.append(applyBtn, importBtn, srcBtn, verifyBtn);
        card.append(actions);
        browseGrid.append(card);
      }
    } catch (e) {
      browseGrid.innerHTML = '';
      browseStatus.textContent='Поиск не выполнен: '+e.message;browseStatus.style.color='#fca5a5';
      notice(e.message, true);
    } finally {
      findBtn.disabled = false;
      findBtn.textContent = '🔍 Найти';
    }
  }

  // --- TAB 2: SCENARIO PANEL ---
  // Render Step 1: Scope & Provider Configuration
  const scopeBox = node('div', null, 'material-search-scope-box');
  const scenarioStatus=node('p','','material-search-label');scenarioStatus.setAttribute('role','status');
  const searchError=e=>{scenarioStatus.textContent='Поиск не выполнен: '+e.message;scenarioStatus.style.color='#fca5a5';notice(e.message,true);};

  const provGroup = node('div', null, 'material-search-controls-group');
  provGroup.append(node('span', 'Источники: ', 'material-search-label'));

  const providerCheckboxes = {};
  for (const p of providersData) {
    if (p.manual_only) continue;
    const lbl = node('label', null, 'material-search-label');
    const cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.value = p.provider_id;
    cb.checked = true;
    providerCheckboxes[p.provider_id] = cb;
    const pLabel = p.name || p.display_name || p.provider_id;
    lbl.append(cb, document.createTextNode(' ' + pLabel));
    provGroup.append(lbl);
  }

  const universeGroup = node('div', null, 'material-search-controls-group');
  universeGroup.append(node('span', 'Тематика: ', 'material-search-label'));
  const universeSelect = node('select', null, 'material-search-select');
  const optGeneral = node('option', '🌿 Природа / География / Факты');
  optGeneral.value = 'nature_geography';
  const optGot = node('option', '🐉 Игра престолов (Game of Thrones)');
  optGot.value = 'game_of_thrones';
  const optHp = node('option', '⚡ Гарри Поттер (Harry Potter)');
  optHp.value = 'harry_potter';
  universeSelect.append(optGeneral, optGot, optHp);
  universeGroup.append(universeSelect);

  const planBtn = button('📋 Составить план запросов', async () => {
    try {
      planBtn.disabled = true;
      planBtn.textContent = 'Составление плана…';
      scenarioStatus.textContent='Составляю поисковые запросы…';scenarioStatus.style.color='';
      const selectedProviders = Object.keys(providerCheckboxes).filter(k => providerCheckboxes[k].checked);
      if (!selectedProviders.length) {
        throw new Error('Выберите хотя бы один источник.');
      }
      const res = await api(`/projects/${projectId}/material-search/plans`, {
        options: {
          discovery_only: true,
          universe_id: universeSelect.value,
          preferred_providers: selectedProviders
        }
      }, 'POST');
      currentPlan = res;
      scenarioStatus.textContent='План готов. Поиск не изменяет монтаж; готовая анимация защищена от автоматической замены.';
      renderPlanSection();
    } catch (e) {
      searchError(e);
    } finally {
      planBtn.disabled = false;
      planBtn.textContent = '📋 Составить план запросов';
    }
  }, 'btn-sm primary');

  const pixabayType = node('select', null, 'material-search-select');
  for (const [value, label] of [['both', 'Фото и видео'], ['video', 'Только видео'], ['photo', 'Только фото']]) {
    const option = node('option', label); option.value = value; pixabayType.append(option);
  }
  const pixabayAutoBtn = button('✨ Подобрать вставки Pixabay по сценарию', async () => {
    pixabayAutoBtn.disabled = true;
    scenarioStatus.textContent='Подготавливаю поиск по проекту…';scenarioStatus.style.color='';
    try {
      currentPlan = await api(`/projects/${projectId}/material-search/plans`, {
        options: { pixabay_scenario: true, discovery_only: true, pixabay_media_type: pixabayType.value, preferred_providers: ['pixabay'] }
      }, 'POST');
      renderPlanSection();
      const job = await api(`/projects/${projectId}/material-search/jobs`, { plan_id: currentPlan.plan_id, providers: ['pixabay'] }, 'POST');
      activeJobId = job.job_id || job.id;
      startJobPolling(activeJobId);
      scenarioStatus.textContent='Поиск запущен. Результаты появятся ниже; монтаж не изменяется.';
    } catch (e) { searchError(e); }
    finally { pixabayAutoBtn.disabled = false; }
  }, 'btn-sm primary');
  const pixabayInfo = node('p', 'До 4 тем сценария, до 8 поисковых запросов. Без DeepSeek. Результаты привязываются к фразам без повторов; скачивание — после выбора.', 'material-search-label');
  if(!autoStart)scopeBox.append(pixabayAutoBtn,pixabayType,pixabayInfo);
  scopeBox.append(provGroup,universeGroup,planBtn,scenarioStatus);
  const advancedSearch=node('details',null,'material-search-scope-box');
  advancedSearch.append(node('summary','Ручные настройки поиска'),scopeBox);
  scenarioPanel.append(autoStart?advancedSearch:scopeBox);
  const autoStatus=node('p',null,'material-search-label');
  autoStatus.setAttribute('role','status');
  const autoButton=button('Искать снова',()=>runAuto(false),'btn-sm');
  const previousButton=button('Последний подбор',()=>showPrevious(),'btn-sm');
  let searchRevision, previousSearch;
  if(autoStart){
    scenarioPanel.prepend(autoStatus,autoButton,previousButton);
    autoStatus.textContent = 'Готовлю поиск по сценарию';
  }

  async function showPrevious(){
    try{
      const previous=previousSearch||await api(`/projects/${projectId}/material-search/auto`);
      if(closed)return;
      if(!previous.job){notice('Сохранённых результатов пока нет.');return;}
      currentPlan=previous.plan;
      activeJobId=previous.job.id;
      planSection.hidden=true;
      startJobPolling(activeJobId);
    }catch(error){notice(error.message,true);}
  }

  async function runAuto(loadSaved){
    if(autoButton.disabled)return;
    autoButton.disabled=previousButton.disabled=true;
    autoStatus.textContent='Проверяю привязку сцен к озвучке';
    try{
      const route=`/projects/${projectId}/material-search/auto`;
      let search=loadSaved?await api(route):null;
      if(search?.job?.state==='completed')previousSearch=search;
      if(closed)return;
      if(!search?.plan?.options?.review_candidates||!['queued','running'].includes(search.job.state)){
        await prepareTimeline?.({progress:message=>{autoStatus.textContent=message;},closed:()=>closed});
        if(closed)return;
        searchRevision=getSelectedClip?.()?.expected_revision;
        autoStatus.textContent='Ищу фото и видео по сценарию в Wikimedia Commons и Pixabay';
        search=await api(route,{review_candidates:true},'POST');
      }
      if(closed)return;
      currentPlan=search.plan;
      activeJobId=search.job.id;
      planSection.hidden=true;
      const timed=currentPlan.options?.voice_segments?.length;
      const subject=currentPlan.options?.search_subject;
      const match=timed?'Привязка по фразам озвучки.':'Привязка по текущему монтажу.';
      autoStatus.textContent=subject?`Поиск по сценарию · ${subject}. ${match}`:match;
      startJobPolling(activeJobId);
    }catch(e){
      if(!closed){
        const message=e.message;
        autoStatus.textContent='Поиск не запущен. '+message;
        notice(message,true);
        autoButton.disabled=previousButton.disabled=false;
      }
    }
  }

  // Dynamic containers
  const planSection = node('div', null, 'material-search-plan-section');
  planSection.hidden = true;
  scenarioPanel.append(planSection);

  const progressBox = node('div', null, 'material-search-progress-box');
  progressBox.hidden = true;
  scenarioPanel.append(progressBox);

  const resultsSection = node('div', null, 'material-search-results-section');
  resultsSection.hidden = true;
  scenarioPanel.append(resultsSection);

  // Functions to render sections
  function renderPlanSection() {
    planSection.innerHTML = '';
    planSection.hidden = false;

    const head = node('div', null, 'material-search-plan-head');
    const titleP = node('h4', 'План запросов по смысловым сегментам озвучки', 'material-search-title');
    const statsP = node('span', `Сегментов: ${currentPlan.segments_count || currentPlan.requirements?.length}, Запросов: ${currentPlan.total_queries}`, 'material-search-plan-stats');
    head.append(titleP, statsP);
    planSection.append(head);

    const reqsList = node('div', null, 'material-search-req-list');
    for (const req of (currentPlan.requirements || [])) {
      const card = node('div', null, 'material-search-req-card' + (req.enabled ? '' : ' disabled'));

      const rHead = node('div', null, 'material-search-req-header');
      const timeSpan = node('span', `⏱ ${((req.start_ms || 0) / 1000).toFixed(1)}c - ${((req.end_ms || 0) / 1000).toFixed(1)}c (${((req.duration_ms || 0) / 1000).toFixed(1)}c)`, 'material-search-req-time');
      const quoteSpan = node('span', `«${req.quote}»`, 'material-search-req-quote');

      const toggleCb = document.createElement('input');
      toggleCb.type = 'checkbox';
      toggleCb.checked = req.enabled;
      toggleCb.title = 'Включить поиск для этого сегмента';
      toggleCb.onchange = async () => {
        try {
          const upd = await api(`/projects/${projectId}/material-search/plans/${currentPlan.plan_id}/update`, {
            requirement_id: req.id,
            enabled: toggleCb.checked
          }, 'POST');
          currentPlan = upd;
          renderPlanSection();
        } catch (e) {
          notice(e.message, true);
        }
      };

      rHead.append(toggleCb, timeSpan, quoteSpan);
      card.append(rHead);

      // Tags & Entities
      const tagsWrap = node('div', null, 'material-search-req-tags');
      for (const ent of (req.subject_entities || [])) {
        tagsWrap.append(node('span', `🏷 ${ent}`, 'material-search-tag entity'));
      }
      for (const mand of (req.mandatory_details || [])) {
        tagsWrap.append(node('span', `✓ ${mand}`, 'material-search-tag'));
      }
      for (const forb of (req.forbidden_substitutions || [])) {
        tagsWrap.append(node('span', `✕ не ${forb}`, 'material-search-tag'));
      }
      card.append(tagsWrap);

      // Queries Input Row
      const qRow = node('div', null, 'material-search-query-row');
      const qInput = node('input', null, 'material-search-query-input');
      qInput.type = 'text';
      qInput.value = (req.effective_queries || []).join(', ');
      qInput.placeholder = 'Поисковые фразы через запятую...';
      qInput.onchange = async () => {
        const queries = qInput.value.split(',').map(s => s.trim()).filter(Boolean);
        try {
          const upd = await api(`/projects/${projectId}/material-search/plans/${currentPlan.plan_id}/update`, {
            requirement_id: req.id,
            user_queries: queries
          }, 'POST');
          currentPlan = upd;
          renderPlanSection();
        } catch (e) {
          notice(e.message, true);
        }
      };

      // Role select
      const roleSel = node('select', null, 'material-search-select');
      const rExact = node('option', 'Точный кадр'); rExact.value = 'exact';
      const rTheme = node('option', 'Иллюстрация темы'); rTheme.value = 'theme';
      const rAtmo = node('option', 'Атмосферный фон'); rAtmo.value = 'atmosphere';
      roleSel.append(rExact, rTheme, rAtmo);
      roleSel.value = req.requested_role || 'exact';
      roleSel.onchange = async () => {
        try {
          const upd = await api(`/projects/${projectId}/material-search/plans/${currentPlan.plan_id}/update`, {
            requirement_id: req.id,
            requested_role: roleSel.value
          }, 'POST');
          currentPlan = upd;
          renderPlanSection();
        } catch (e) {
          notice(e.message, true);
        }
      };

      qRow.append(node('span', 'Запросы:', 'material-search-label'), qInput, roleSel);
      card.append(qRow);
      reqsList.append(card);
    }
    const queryDetails=node('details');queryDetails.open=!currentPlan.options?.pixabay_scenario;
    queryDetails.append(node('summary',`Сегменты и запросы (${currentPlan.requirements?.length||0})`),reqsList);planSection.append(queryDetails);

    // Launch Search Button
    const launchBtn = button('🚀 Начать поиск и проверку материалов', async () => {
      try {
        launchBtn.disabled = true;
        launchBtn.textContent = 'Запуск задачи…';
        const selectedProviders = Object.keys(providerCheckboxes).filter(k => providerCheckboxes[k].checked);
        const jobRes = await api(`/projects/${projectId}/material-search/jobs`, {
          plan_id: currentPlan.plan_id,
          providers: selectedProviders
        }, 'POST');
        activeJobId = jobRes.job_id || jobRes.id;
        startJobPolling(activeJobId);
      } catch (e) {
        notice(e.message, true);
        launchBtn.disabled = false;
        launchBtn.textContent = '🚀 Начать поиск и проверку материалов';
      }
    }, 'btn-sm primary');
    planSection.append(launchBtn);
  }

  function startJobPolling(jobId) {
    clearTimeout(pollTimer);
    progressBox.hidden=false;
    resultsSection.hidden=true;
    async function poll(){
      try{
        const job=await api(`/projects/${projectId}/material-search/jobs/${jobId}`);
        if(closed||activeJobId!==jobId)return;
        renderProgress(job);
        if(job.state==='completed'){
          const found=await api(`/projects/${projectId}/material-search/jobs/${jobId}/candidates`);
          if(closed||activeJobId!==jobId)return;
          const candidates=found.candidates||[];
          if(job.stage==='placement_done'){
            previousSearch={job,plan:currentPlan};
            autoStatus.textContent=job.current_step;
            if(candidates.some(c=>c.is_selected)){
              try{
                const edit=await api(`/projects/${projectId}/edit`);
                if(!closed&&activeJobId===jobId)onDocumentChanged?.(edit.document,edit.revision,edit.sources,searchRevision);
              }catch(error){notice(error.message,true);}
            }
          }
          if(!closed&&activeJobId===jobId){
            if(currentPlan.options?.review_candidates){
              previousSearch={job,plan:currentPlan};
              autoStatus.textContent=job.current_step;
              progressBox.hidden=true;
            }
            renderResults(candidates);
          }
          autoButton.disabled=previousButton.disabled=false;
        }else if(['failed','cancelled','interrupted'].includes(job.state)){
          throw Error(job.state==='cancelled'?'Поиск остановлен.':job.error_message||job.current_step||'Ошибка поиска материалов.');
        }else pollTimer=setTimeout(poll,1200);
      }catch(e){
        if(closed||activeJobId!==jobId)return;
        searchError(e);
        if(autoStart)autoStatus.textContent=e.message;
        autoButton.disabled=previousButton.disabled=false;
      }
    }
    void poll();
  }

  function renderProgress(job) {
    progressBox.innerHTML = '';
    const pct = Math.round((job.progress || 0) * 100);

    const barBg = node('div', null, 'material-search-progress-bar-bg');
    const barFill = node('div', null, 'material-search-progress-bar-fill');
    barFill.style.width = `${pct}%`;
    barBg.append(barFill);

    const infoRow = node('div', null, 'material-search-progress-info');
    infoRow.append(node('span', job.current_step || 'Поиск материалов…'));
    infoRow.append(node('span', `${pct}% (${job.processed_queries || 0} / ${job.total_queries || 0} запросов, кандидатов: ${job.total_candidates || 0})`));

    const cancelBtn = button('Остановить', async () => {
      try {
        await api(`/projects/${projectId}/material-search/jobs/${job.id}/cancel`, {}, 'POST');
        notice('Отмена запрошена...');
      } catch (e) {
        notice(e.message, true);
      }
    }, 'btn-sm danger');

    progressBox.append(barBg,infoRow);
    if(['queued','running'].includes(job.state))progressBox.append(cancelBtn);
  }

  function renderResults(candidates) {
    if(currentPlan.options?.auto_scenario){
      renderAutoResults(candidates);
      return;
    }
    resultsSection.innerHTML = '';
    resultsSection.hidden = false;

    if (!candidates.length) {
      resultsSection.append(node('p', 'По заданным критериям кандидатов не найдено. Попробуйте уточнить ключевые слова в плане.'));
      return;
    }

    // Group candidates by requirement_id
    const groups = {};
    for (const c of candidates) {
      if (!groups[c.requirement_id]) groups[c.requirement_id] = [];
      groups[c.requirement_id].push(c);
    }

    for (const req of (currentPlan.requirements || [])) {
      const cands = groups[req.id] || [];
      if (!cands.length) continue;

      const groupWrap = node('div', null, 'material-search-segment-group');
      const gTitle = node('div', null, 'material-search-segment-title');
      gTitle.append(node('span', `🎬 Сегмент: «${req.quote}»`));
      gTitle.append(node('span', `(${cands.length} найдено)`, 'material-search-plan-stats'));
      groupWrap.append(gTitle);

      const grid = node('div', null, 'material-search-grid');
      for (const cand of cands) {
        const item = cand.candidate || {};
        const card = node('div', null, 'material-search-card' + (cand.is_selected ? ' applied' : ''));

        // Preview Wrap
        const prevWrap = node('div', null, 'material-search-preview-wrap');
        const img = node('img', null, 'material-search-preview-img');
        img.src = item.preview_url || item.thumbnail_url || item.download_url || '';
        img.loading = 'lazy';
        prevWrap.append(img);

        // Badges
        const badgesWrap = node('div', null, 'material-search-card-badges');
        const pBadge = node('span', item.provider || cand.provider, `badge-prov ${item.provider || cand.provider}`);
        const sBadge = node('span', cand.semantic_status === 'matched' ? '✓ Совпадает' : cand.semantic_status === 'rejected' ? '✕ Отклонено' : '⚠ Нужна проверка', `badge-status ${cand.semantic_status}`);
        badgesWrap.append(pBadge, sBadge);
        prevWrap.append(badgesWrap);
        card.append(prevWrap);

        // Content
        const content = node('div', null, 'material-search-card-content');
        const cTitle = node('div', item.title || 'Без названия', 'material-search-card-title');
        cTitle.title = item.title || '';
        content.append(cTitle);

        const meta = node('div', null, 'material-search-card-meta');
        const authorLine = node('div', `Автор: ${item.author || 'Не указан'}`);
        const licLine = node('div', `Лицензия: ${item.license_name || 'Не указана'}`);
        const dimLine = node('div', `Размер: ${item.width || 0}x${item.height || 0} (${item.media_type === 'video' ? 'Видео' : 'Фото'})`);
        meta.append(authorLine, licLine, dimLine);
        content.append(meta);

        // Reasons
        const reasonsList = cand.reasons || [];
        if (reasonsList.length) {
          const rBox = node('div', reasonsList.join(' • '), 'material-search-card-reasons');
          content.append(rBox);
        }

        // Actions
        const actions = node('div', null, 'material-search-card-actions');
        if (item.source_page_url) {
          const srcLink = button('Источник ↗', () => {
            window.open(item.source_page_url, '_blank', 'noopener,noreferrer');
          }, 'btn-sm');
          actions.append(srcLink);
        }

        // Apply / Rollback buttons
        if (cand.is_selected) {
          const rollBtn = button('↩ Откатить', async () => {
            try {
              rollBtn.disabled = true;
              rollBtn.textContent = 'Откат…';
              const res = await api(`/projects/${projectId}/material-search/candidates/rollback`, {
                origin_clip_ids: cand.origin_clip_ids || req.origin_clip_ids
              }, 'POST');
              cand.is_selected = 0;
              notice('Материал удалён, оригинальная сцена восстановлена.');
              card.classList.remove('applied');
              onDocumentChanged?.(res.document, res.revision);
            } catch (e) {
              notice(e.message, true);
            } finally {
              rollBtn.disabled = false;
              rollBtn.textContent = '↩ Откатить';
            }
          }, 'btn-sm danger');
          actions.append(rollBtn);
        } else if((req.origin_clip_ids||[]).some(id=>(currentPlan.options?.protected_clip_ids||[]).includes(id))) {
          content.append(node('p','Исходная сцена — готовое видео или анимация. Автоматическая замена защищена.'));
          const importBtn=button('Добавить в медиатеку',async()=>{
            importBtn.disabled=true;try{await api(`/projects/${projectId}/material-search/candidates/${cand.id}/import`,{},'POST');importBtn.textContent='Добавлено в медиатеку';notice('Материал добавлен в медиатеку. Монтаж не изменён.');}catch(e){importBtn.disabled=false;searchError(e);}
          },'btn-sm primary');actions.append(importBtn);
        } else {
          const applyBtn = button('✓ Применить к сцене', async () => {
            try {
              applyBtn.disabled = true;
              applyBtn.textContent = 'Применение…';
              const res = await api(`/projects/${projectId}/material-search/candidates/${cand.id}/apply`, {}, 'POST');
              cand.is_selected = 1;
              notice('Материал успешно наложен на сегмент!');
              card.classList.add('applied');
              onDocumentChanged?.(res.document, res.revision);
            } catch (e) {
              notice(e.message, true);
            } finally {
              applyBtn.disabled = false;
              applyBtn.textContent = '✓ Применить к сцене';
            }
          }, 'btn-sm primary');
          actions.append(applyBtn);
        }

        content.append(actions);
        card.append(content);
        grid.append(card);
      }
      groupWrap.append(grid);
      resultsSection.append(groupWrap);
    }
  }

  function renderAutoResults(candidates){
    resultsSection.replaceChildren();
    resultsSection.hidden=false;
    const time=ms=>{
      const s=Math.floor(ms/1000), minutes=Math.floor(s/60);
      return `${minutes}:${String(s%60).padStart(2,'0')}`;
    };
    const byRequirement=new Map();
    for(const c of candidates){
      const list=byRequirement.get(c.requirement_id)||[];
      list.push(c);byRequirement.set(c.requirement_id,list);
    }
    const reqs=(currentPlan.requirements||[]).filter(req=>byRequirement.has(req.id)&&
      Number.isFinite(req.start_ms)&&Number.isFinite(req.end_ms)).sort((a,b)=>a.start_ms-b.start_ms);
    if(!reqs.length){
      resultsSection.append(node('p','Подходящих материалов для предложенных мест не найдено.'));
      const envato=envatoList();if(envato)resultsSection.append(envato);
      return;
    }
    // Одно место на таймлайне = одна карточка: лучший кадр уже выбран, ниже до 5 запасных.
    // Пользователь только убирает лишнее или меняет кадр; на таймлайн ничего не ставится без кнопки.
    const voiceSegments=new Set(currentPlan.options.voice_segments||[]);
    const SPARES=5;
    const grid=node('div',null,'material-search-grid material-search-places');
    const actions=node('div',null,'material-search-apply-bar');
    const feedback=node('div',null,'material-search-apply-feedback');
    const status=node('p',null,'material-search-apply-status');
    status.setAttribute('role','status');
    const counter=node('span',null,'material-search-apply-count');
    const places=[];
    let applying=false;
    const chosenPlaces=()=>places.filter(place=>place.include&&!place.applied);
    const plural=count=>count%10===1&&count%100!==11?'вставку':
      count%10>=2&&count%10<=4&&(count%100<12||count%100>14)?'вставки':'вставок';

    const apply=button('',async()=>{
      const chosen=chosenPlaces();
      if(applying||!chosen.length)return;
      applying=true;
      autoButton.disabled=previousButton.disabled=true;
      const before=getSelectedClip?.()?.expected_revision;
      let last,revision=before,added=0;
      const failures=[];
      refresh();
      try{
        for(const [index,place] of chosen.entries()){
          const {req,note}=place,candidate=place.current;
          status.textContent=`Ставлю ${index+1} из ${chosen.length}…`;
          note.textContent='Скачиваю и ставлю…';
          try{
            last=await api(`/projects/${projectId}/material-search/candidates/${candidate.id}/apply`,
              {cover_animated:true,user_confirmed:true,expected_revision:revision},'POST');
            revision=last.revision;
            candidate.is_selected=1;
            place.applied=true;
            note.textContent='На таймлайне';
            added++;
          }catch(error){
            note.textContent=error.message;
            failures.push(`${time(req.start_ms)} · ${error.message}`);
          }
        }
        status.textContent=`Поставлено ${added} из ${chosen.length}.`;
        if(failures.length){
          const details=node('details'),list=node('ul');
          for(const message of failures)list.append(node('li',message));
          details.append(node('summary',`Не поставлено: ${failures.length}`),list);
          feedback.append(details);
        }
        if(last){
          onDocumentChanged?.(last.document,last.revision,last.sources,before);
          notice(`На таймлайн поставлено вставок: ${added}.`);
        }
      }finally{
        applying=false;
        autoButton.disabled=previousButton.disabled=false;
        refresh();
      }
    },'btn-sm primary');
    const clearAll=button('Снять все',()=>{for(const place of places)if(!place.applied)place.include=false;refresh();},'btn-sm');

    const preview=(item,className,playable)=>{
      const title=item.title||'Материал для вставки';
      if(playable&&item.media_type==='video'&&item.preview_url){
        const video=node('video',null,className);
        video.src=item.preview_url;video.poster=item.thumbnail_url||'';
        video.controls=true;video.preload='none';video.playsInline=true;video.muted=true;
        return video;
      }
      const img=node('img',null,className);
      img.src=item.thumbnail_url||item.preview_url||'';img.alt=title;img.loading='lazy';
      return img;
    };
    const describe=item=>[item.provider==='commons'?'Wikimedia Commons':'Pixabay',
      item.media_type==='video'?'видео':'фото',item.license_name].filter(Boolean).join(' · ');

    function drawPlace(place){
      const item=place.current.candidate||{};
      const title=item.title||'Материал для вставки';
      place.wrap.replaceChildren(preview(item,'material-search-preview-img',true));
      place.title.textContent=title;
      place.seen.textContent=item.picture_check?`ИИ видит: ${item.picture_check.why||"подходит"}`:"";
      place.meta.textContent=describe(item);
      place.check.setAttribute('aria-label',`Ставить ${title} · ${place.timing}`);
      place.source.onclick=e=>{e.preventDefault();openExternal(item.source_page_url);};
      place.source.disabled=!item.source_page_url;
      place.strip.replaceChildren();
      for(const option of place.options){
        if(option===place.current)continue;
        const data=option.candidate||{};
        const thumb=button('',()=>{place.current=option;place.include=true;drawPlace(place);refresh();},'material-search-spare');
        thumb.title=`${data.title||'Вариант'} · ${describe(data)}`;
        thumb.setAttribute('aria-label',`Заменить на ${data.title||'вариант'} · ${place.timing}`);
        thumb.append(preview(data,'material-search-spare-img',false));
        if(data.media_type==='video')thumb.append(node('span','▶','material-search-spare-kind'));
        place.strip.append(thumb);
      }
      place.strip.hidden=!place.strip.children.length;
    }

    function refresh(){
      const count=chosenPlaces().length;
      apply.textContent=count?`Поставить ${count} ${plural(count)}`:'Нечего ставить';
      apply.disabled=applying||!count;
      clearAll.disabled=applying||!count;
      for(const place of places){
        place.check.checked=place.include||place.applied;
        place.check.disabled=applying||place.applied;
        place.card.classList.toggle('applied',place.applied);
        place.card.classList.toggle('excluded',!place.include&&!place.applied);
        for(const thumb of place.strip.children)thumb.disabled=place.applied||applying;
      }
      counter.textContent=`Встанет ${count} из ${places.length}`;
    }

    for(const req of reqs){
      const ranked=byRequirement.get(req.id).sort((a,b)=>
        (a.semantic_status==='rejected')-(b.semantic_status==='rejected')||(b.rank_score||0)-(a.rank_score||0));
      const applied=ranked.find(candidate=>candidate.is_selected);
      const options=ranked.slice(0,SPARES+1);
      if(applied&&!options.includes(applied))options.unshift(applied);
      const timing=`${time(req.start_ms)}–${time(req.end_ms)} · ${voiceSegments.has(req.segment_key)?'по озвучке':'по монтажу'}`;
      const card=node('article',null,'material-search-card material-search-place');
      const wrap=node('div',null,'material-search-preview-wrap');
      const content=node('div',null,'material-search-card-content');
      const check=node('input');check.type='checkbox';
      const label=node('label',null,'material-search-place-head');
      label.append(check,document.createTextNode(' '+timing));
      const titleNode=node('div',null,'material-search-card-title');
      const meta=node('div',null,'material-search-card-meta');
      const source=button('Источник ↗',null,'btn-sm');
      const strip=node('div',null,'material-search-spares');
      const note=node('div',applied?'На таймлайне':'','material-search-card-reasons');
      const seen=node('div',null,'material-search-card-meta');
      const place={req,card,wrap,check,title:titleNode,meta,seen,source,strip,note,timing,options,
        current:applied||options[0],applied:Boolean(applied),
        include:!applied&&options[0]?.semantic_status!=='rejected'};
      check.onchange=()=>{place.include=check.checked;refresh();};
      content.append(label,node('p',req.quote,'material-search-card-reasons'),titleNode,seen,meta,strip,source,note);
      card.append(wrap,content);
      grid.append(card);
      places.push(place);
      drawPlace(place);
    }
    refresh();
    feedback.append(counter,status);
    actions.append(feedback,clearAll,apply);
    resultsSection.append(node('h3',`Найденные кадры · ${places.length}`),
      node('p','Для каждого места уже выбран лучший кадр. Снимите галочку, чтобы не ставить, или нажмите на запасной кадр, чтобы заменить. На таймлайн встанет только то, что оставите. Где достойного кадра не нашлось, вставки нет — это лучше случайной картинки.'),grid,actions);
    const envato=envatoList();if(envato)resultsSection.append(envato);
  }

  // Places without a good free file go to Envato: the person asks Claude there with this text.
  function envatoList(){
    if(currentPlan.options?.ai_stock!==true||!currentPlan.plan_id)return null;
    const box=node('details',null,'material-search-envato'),text=node('textarea'),all=node('input'),label=node('label'),note=node('p');
    box.append(node('summary','Список для Envato'));note.setAttribute('role','status');
    text.readOnly=true;text.rows=12;text.setAttribute('aria-label','Список материалов для Envato');all.type='checkbox';
    label.append(all,document.createTextNode(' И те места, где кадр уже нашёлся'));
    const copy=button('Скопировать',async()=>{
      try{await navigator.clipboard.writeText(text.value);note.textContent='Скопировано. Вставьте в чат Claude, где подключён Envato.';}
      catch{text.select();note.textContent='Выделено: нажмите Ctrl+C.';}
    },'btn-sm primary');
    const load=async()=>{
      note.textContent='Составляю…';copy.disabled=true;
      try{
        const found=await api(`/projects/${projectId}/material-search/plans/${currentPlan.plan_id}/shot-list`,{everything:all.checked},'POST');
        text.value=found.text;text.hidden=copy.hidden=!found.places;copy.disabled=false;
        note.textContent=found.places?`Мест в списке: ${found.places}. Выбранные файлы добавьте кнопкой «Добавить фото / видео».`:'Для всех мест кадры уже нашлись.';
      }catch(error){text.hidden=copy.hidden=true;note.textContent=error.message;}
    };
    all.onchange=load;box.ontoggle=()=>{if(box.open)void load();};
    box.append(node('p','Текст для чата Claude, к которому подключён ваш Envato: там подберут платные кадры для мест, где бесплатных не нашлось.'),label,text,copy,note);
    return box;
  }

  function openCreditsModal(creditsText) {
    const credOverlay = node('div', null, 'material-search-overlay');
    const credModal = node('div', null, 'material-search-modal');
    credModal.style.maxWidth = '700px';
    credModal.style.height = 'auto';

    const cHead = node('div', null, 'material-search-header');
    cHead.append(node('h3', '📜 Титры и лицензии использованных материалов', 'material-search-title'));
    const cClose = node('button', '✕', 'material-search-close');
    cClose.onclick = () => credOverlay.remove();
    cHead.append(cClose);

    const cBody = node('div', null, 'material-search-body');
    const pre = node('pre', creditsText, 'material-credits-pre');
    const copyBtn = button('📋 Скопировать текст для описания', () => {
      navigator.clipboard.writeText(creditsText);
      notice('Титры скопированы в буфер обмена!');
    }, 'btn-sm primary');

    cBody.append(pre, copyBtn);
    credModal.append(cHead, cBody);
    credOverlay.append(credModal);
    document.body.append(credOverlay);
  }
  if (autoStart && initialTab === 'scenario') void scenarioTabBtn.onclick();
}
