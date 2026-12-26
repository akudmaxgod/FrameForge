"""What is being worked on right now, per project, for the «Проекты» indicator."""
import json
from datetime import datetime, timedelta, timezone

from .flow_queue import _alive, _working, lanes, project_on

LOCAL_STATES = ('preparing', 'submitted', 'running', 'saving', 'reconciling')
PURPOSES = {'analysis': 'Анализ сценария', 'casting': 'Подбор персонажей', 'edit_audio': 'Обработка звука'}
EXPORT_KEPT = timedelta(hours=24)      # a finished export stays in sight this long, unless the user puts it away
EXPORT_BROKEN = {'failed': 'Экспорт не получился', 'interrupted': 'Экспорт прерван'}
QUEUE_NOTES = {
    'waiting': ('wait', 'Ждёт в очереди'),
    'paused': ('wait', 'Очередь на паузе'),
    'check': ('attention', 'Нужна ваша проверка'),
    'problem': ('attention', 'Не получилось'),
}


def _percent(done, total):
    return max(0, min(100, round(done * 100 / total))) if total else None


def _task(label, state='work', percent=None, detail=''):
    return {'label': label, 'state': state, 'percent': percent, 'detail': detail}


def _progress(raw):
    # generations.progress is JSON such as {"stage": ..., "percent": ...}.
    try:
        value = json.loads(raw or '{}')
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def snapshot(app, service, now):
    db = service.db
    tasks = {}

    def add(project_id, task):
        tasks.setdefault(project_id, []).append(task)

    def frames(project_id):
        row = db.one('''SELECT COUNT(*) AS total,
            SUM(CASE WHEN active_generation_id IS NOT NULL THEN 1 ELSE 0 END) AS ready
            FROM scenes WHERE project_id=?''', (project_id,))
        return row['ready'] or 0, row['total']

    def frame_task(project_id, label, state):
        ready, total = frames(project_id)
        return _task(label, state, _percent(ready, total), f'{ready} из {total}' if total else '')

    # Frames going through a Flow tab.
    with app.flow_bridge_v1_lock:
        working = {project_on(lane, now) for lane in lanes(app, service.settings())
                   if _alive(lane, now) and _working(lane)} - {None}
        queued = [(row['project_id'], row['state']) for row in app.flow_queue.entries]
    for project_id in working:
        add(project_id, frame_task(project_id, 'Генерация кадров', 'work'))
    for project_id, state in queued:
        if project_id in working:
            continue
        if state == 'running':
            add(project_id, frame_task(project_id, 'Ждёт вкладку Flow', 'wait'))
        elif state in QUEUE_NOTES:
            kind, label = QUEUE_NOTES[state]
            add(project_id, frame_task(project_id, label, kind))

    marks = ','.join('?' * len(LOCAL_STATES))
    for row in db.all(f'''SELECT project_id,purpose,state,MAX(progress) AS progress FROM generations
            WHERE state IN ({marks}) OR (state='queued' AND purpose IN ('analysis','casting','edit_audio'))
            GROUP BY project_id,purpose''', LOCAL_STATES):
        label = PURPOSES.get(row['purpose'])
        if label:
            progress = _progress(row['progress'])
            add(row['project_id'], _task(label, 'work', progress.get('percent') or None, str(progress.get('stage') or '')[:120]))
        elif row['project_id'] not in working:
            add(row['project_id'], frame_task(row['project_id'], 'Генерация кадров', 'work'))

    for row in db.all("SELECT project_id,state,progress FROM voice_jobs WHERE state IN ('queued','running','downloading')"):
        add(row['project_id'], _task('Озвучка', 'work', round(row['progress'] or 0) or None,
                                     'скачивается' if row['state'] == 'downloading' else ''))
    # The last export of a project: how it goes, and then what came out of it.
    since = (datetime.fromtimestamp(now, timezone.utc) - EXPORT_KEPT).isoformat()
    for row in db.all('''SELECT id,project_id,status,progress,stage,error,asset_id,updated_at,MAX(created_at) AS made FROM edit_exports
            WHERE status!='cancelled' AND NOT (status IN ('failed','interrupted') AND cancel_requested=1) GROUP BY project_id'''):
        task = None
        if row['status'] in ('queued', 'running'):
            task = _task('Экспорт видео', 'work', round(row['progress'] or 0), row['stage'] or '')
        elif row['updated_at'] < since:
            continue
        elif row['status'] in EXPORT_BROKEN:
            task = _task(EXPORT_BROKEN[row['status']], 'attention', None, (row['error'] or 'Запустите его снова в «Монтаже».')[:200])
        elif row['status'] == 'completed' and row['asset_id']:
            task = {**_task('Видео готово', 'done'), 'url': f"/api/assets/{row['asset_id']}?download=1", 'at': row['updated_at']}
        if task:
            add(row['project_id'], {**task, 'export': row['id']})
    for row in db.all("""SELECT project_id,processed_segments,total_segments FROM media_analysis_jobs
            WHERE state IN ('queued','running')"""):
        add(row['project_id'], _task('Разбор своих материалов', 'work',
                                     _percent(row['processed_segments'], row['total_segments'])))
    for row in db.all("""SELECT project_id,processed_queries,total_queries FROM material_search_jobs
            WHERE state IN ('queued','running')"""):
        add(row['project_id'], _task('Поиск материалов', 'work',
                                     _percent(row['processed_queries'], row['total_queries'])))
    for row in db.all("""SELECT project_id,COUNT(*) AS count FROM veo_jobs
            WHERE status IN ('generating_veo','generating_omni') GROUP BY project_id"""):
        add(row['project_id'], _task('Анимация кадров', 'work', None, f"в работе: {row['count']}"))

    wanted = set(tasks)
    current = getattr(service, 'active_project_id', None)
    if current:
        wanted.add(current)
    projects = []
    for project_id in wanted:
        row = db.one('''SELECT title FROM projects WHERE id=?
            AND NOT EXISTS (SELECT 1 FROM project_trash WHERE project_id=projects.id)''', (project_id,))
        if not row:
            continue
        own = tasks.get(project_id, [])
        projects.append({
            'id': project_id, 'title': row['title'], 'current': project_id == current,
            'busy': any(task['state'] == 'work' for task in own),
            'attention': any(task['state'] == 'attention' for task in own),
            'tasks': own, 'stages': _stages(db, project_id, frames(project_id)),
        })
    projects.sort(key=lambda item: (not item['busy'], not item['attention'], not item['tasks'], item['title']))
    return {'projects': projects}


def _stages(db, project_id, frames):
    ready, total = frames
    has = lambda sql: db.one(sql, (project_id,)) is not None
    stage = lambda label, state, note='': {'label': label, 'state': state, 'note': note}
    return [
        stage('Сцены', 'done' if total else 'todo'),
        stage('Кадры', 'done' if total and ready == total else 'part' if ready else 'todo',
              f'{ready}/{total}' if total else ''),
        stage('Озвучка', 'done' if has('SELECT 1 FROM voice_selection WHERE project_id=?') else 'todo'),
        stage('Монтаж', 'done' if has('SELECT 1 FROM project_edits WHERE project_id=?') else 'todo'),
        stage('Видео', 'done' if has("SELECT 1 FROM edit_exports WHERE project_id=? AND status='completed'") else 'todo'),
    ]
