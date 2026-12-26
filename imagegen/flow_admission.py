"""Reserve bounded Flow frame slots before the browser spends a generation."""
import logging
import sqlite3
import time
from contextlib import contextmanager
from .domain import DomainError, fingerprint


# The browser normally stops waiting after four minutes. An expired slot
# keeps its request record and can still accept a late image.
RESERVATION_TTL_SECONDS = 600
DEFAULT_FLOW_IMAGE_CONCURRENCY = 8
MAX_FLOW_IMAGE_CONCURRENCY = 12
# A Flow request whose result never reached FrameForge this long after its
# slot expired is treated as lost: the frame may be generated again, so a
# lost answer can never leave a hole in the story.
ABANDON_UNKNOWN_AFTER_SECONDS = 20 * 60
LATE_STATES = ('failed', 'busy', 'rate_limited', 'superseded')


_LOG = logging.getLogger(__name__)


class _MeasuredCursor(sqlite3.Cursor):
    def execute(self, *args):
        start = time.perf_counter()
        try:
            return super().execute(*args)
        finally:
            self.connection.sql_seconds += time.perf_counter() - start

    def fetchone(self):
        start = time.perf_counter()
        try:
            return super().fetchone()
        finally:
            self.connection.sql_seconds += time.perf_counter() - start


class _MeasuredConnection(sqlite3.Connection):
    sql_seconds = 0.0

    def execute(self, *args):
        return self.cursor(factory=_MeasuredCursor).execute(*args)


class FlowAdmission:
    def __init__(self,service):
        self.service=service
        path=service.root/'google_api'/'flow_admission.sqlite';path.parent.mkdir(parents=True,exist_ok=True)
        self.path=path
        with self.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS admissions(request_id TEXT PRIMARY KEY,project TEXT,scene TEXT,revision INTEGER,prompt_hash TEXT,state TEXT)')
            db.execute("CREATE INDEX IF NOT EXISTS admissions_reserved_project ON admissions(project) WHERE state='reserved'")
            db.execute("CREATE INDEX IF NOT EXISTS admissions_uploaded_scene ON admissions(project,scene,revision) WHERE state='uploaded'")
            db.execute("CREATE INDEX IF NOT EXISTS admissions_uncertain_scene ON admissions(project,scene,revision) WHERE state='uncertain'")
            db.execute('CREATE TABLE IF NOT EXISTS reservation_leases(request_id TEXT PRIMARY KEY,expires_at REAL NOT NULL)')
            db.execute("INSERT OR IGNORE INTO reservation_leases SELECT request_id,? FROM admissions WHERE state='reserved'",
                       (time.time() + RESERVATION_TTL_SECONDS,))
            db.execute('CREATE TABLE IF NOT EXISTS request_documents(request_id TEXT PRIMARY KEY,prompt TEXT NOT NULL,source_contract_hash TEXT,wire_version TEXT)')
            db.execute('''CREATE TABLE IF NOT EXISTS recovery_requests(
                project TEXT NOT NULL, scene TEXT NOT NULL, revision INTEGER NOT NULL,
                previous_request TEXT NOT NULL, request_id TEXT NOT NULL UNIQUE,
                PRIMARY KEY(project, scene, revision))''')
            db.execute('''CREATE TABLE IF NOT EXISTS recovery_retry_permits(
                request_id TEXT PRIMARY KEY, previous_request TEXT NOT NULL, used INTEGER NOT NULL DEFAULT 0)''')

    @contextmanager
    def db(self):
        measure = _LOG.isEnabledFor(logging.DEBUG)
        opened = time.perf_counter()
        connection = sqlite3.connect(self.path, timeout=30,
                                     factory=_MeasuredConnection if measure else sqlite3.Connection)
        connection.row_factory = sqlite3.Row
        begin = time.perf_counter()
        acquired = None
        try:
            # Use the inherited execute here so SQLite's lock wait never lands in SQL timing.
            sqlite3.Connection.execute(connection, 'BEGIN IMMEDIATE')
            acquired = time.perf_counter()
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            finished = time.perf_counter()
            if measure:
                _LOG.debug(
                    "Flow admission open_ms=%.3f begin_wait_ms=%.3f sql_ms=%.3f lock_held_ms=%.3f",
                    (begin - opened) * 1000, ((acquired or finished) - begin) * 1000,
                    connection.sql_seconds * 1000, (finished - (acquired or finished)) * 1000)
            connection.close()

    def authorize_missing_recovery_retry(self, project_id, scene_id, request_id=None):
        """Allow one explicit retry of a still-missing frame with an unknown replacement."""
        scene = self.service.scene(scene_id)
        if scene['project_id'] != project_id or scene.get('active_generation_id'):
            return False
        with self.db() as db:
            return bool(db.execute('''INSERT OR IGNORE INTO recovery_retry_permits(request_id,previous_request)
                SELECT r.request_id,r.previous_request FROM recovery_requests r
                JOIN admissions a ON a.request_id=r.request_id
                WHERE r.project=? AND r.scene=? AND r.revision=? AND a.state='uncertain'
                  AND (? IS NULL OR r.request_id=?)
                  AND (SELECT count(*) FROM recovery_retry_permits p
                       WHERE p.previous_request=r.previous_request AND p.used=1) < 2 ''',
                (project_id,scene_id,scene['current_revision'],request_id,request_id)).rowcount or db.execute(
                    """SELECT 1 FROM recovery_retry_permits p
                       JOIN recovery_requests r ON r.request_id=p.request_id
                       JOIN admissions a ON a.request_id=r.request_id
                       WHERE p.request_id=? AND p.used=0 AND r.project=? AND r.scene=?
                         AND r.revision=? AND a.state='uncertain'""",
                    (request_id,project_id,scene_id,scene['current_revision'])).fetchone())

    def claim(self,scene_id,request_id,revision,prompt,*,recovery_of=None,recover_unknown=False,reference_asset_ids=None,
              adapter_project_id=None,adapter_image_concurrency=DEFAULT_FLOW_IMAGE_CONCURRENCY):
        if self.service.settings().get('google_queue_enabled') is not True:
            return {'enabled':False,'allowed':True}
        if not isinstance(request_id,str) or not 1<=len(request_id)<=100 or type(revision) is not int or not isinstance(prompt,str) or not prompt.strip():
            raise DomainError('Некорректное задание Flow.',400)
        if recovery_of is not None and (not isinstance(recovery_of,str) or not 1<=len(recovery_of)<=100 or recovery_of==request_id):
            raise DomainError('Некорректный исходный запрос Flow.',400)
        scene=self.service.scene(scene_id);pid=scene['project_id']
        if revision!=scene['current_revision']:
            raise DomainError('Кадр изменился. Старое задание Flow не запущено.',409)
        from .google_queue import configured_queue
        if configured_queue(self.service.root,self.service.settings()).project_paused(pid):
            return {'enabled':True,'allowed':False,'reason':'Проект на паузе.'}
        if self.service.db.one("SELECT id FROM generations WHERE scene_id=? AND scene_revision=? AND state='queued' AND cancel_requested=0 AND json_extract(snapshot,'$.plan_review_wait') IS NOT NULL LIMIT 1",(scene_id,revision)):
            return {'enabled':True,'allowed':False,'reason':'Ожидается проверка смысла сцен.'}
        if self.service.settings().get('source_contract_enabled') is True:
            project=self.service.project(pid)
            channel=self.service.db.one('SELECT profile_type FROM channel_profiles WHERE id=?',(project.get('channel_profile_id'),))
            if channel and channel['profile_type']=='forgotten_cities':
                preflight=self.service.project_preflight(pid)
                if not preflight.get('ok'):
                    return {'enabled':True,'allowed':False,'state':'blocked_preflight',
                            'reason':'; '.join(e['message'] for e in preflight.get('errors',[])[:3]),
                            'errors':preflight.get('errors',[])}
        signature=fingerprint(prompt)
        snapshot = None
        if reference_asset_ids is not None or 'Use the following source-grounded visual direction.' in prompt:
            from .scene_continuity import check_episode_manifest
            error = check_episode_manifest(self.service, scene, prompt, reference_asset_ids)
            if error:
                return {'enabled':True,'allowed':False,'state':'episode_blocked','reason':error}
        elif self.service.settings().get('source_contract_enabled') is True:
            from .final_prompt_review import check
            snapshot=self.service.scene_snapshot(scene)
            result=check(self.service,snapshot,prompt)
            if not result['allowed']:
                return {'enabled':True,'allowed':False,'state':result['status'],'reason':result['reason'],
                    'job_id':result.get('job_id'),'next_retry_at':result.get('next_retry_at')}
        with self.db() as db:
            # Release attempts superseded by a newer upload for this revision.
            # A deliberate regeneration can follow an already saved upload
            # without changing the scene revision.
            db.execute('''UPDATE admissions AS a SET state='superseded'
                WHERE a.project=? AND a.state='reserved' AND EXISTS (
                  SELECT 1 FROM admissions AS done WHERE done.project=a.project
                    AND done.scene=a.scene AND done.revision=a.revision
                    AND done.state='uploaded' AND done.rowid>a.rowid)''',(pid,))
            db.execute('''UPDATE admissions SET state='uncertain' WHERE project=? AND state='reserved'
                AND request_id IN (SELECT request_id FROM reservation_leases WHERE expires_at<=?)''',(pid,time.time()))
            if not scene.get('active_generation_id'):
                lost=[row['request_id'] for row in db.execute('''SELECT a.request_id FROM admissions a
                    LEFT JOIN reservation_leases l ON l.request_id=a.request_id
                    WHERE a.project=? AND a.scene=? AND a.revision=? AND a.state='uncertain'
                      AND COALESCE(l.expires_at,0)<=?''',(pid,scene_id,revision,time.time()-ABANDON_UNKNOWN_AFTER_SECONDS))]
                if lost:
                    marks=','.join('?'*len(lost))
                    db.execute(f"UPDATE admissions SET state='abandoned' WHERE request_id IN ({marks})",lost)
                    db.execute(f'DELETE FROM recovery_requests WHERE project=? AND scene=? AND revision=? AND (request_id IN ({marks}) OR previous_request IN ({marks}))',
                               (pid,scene_id,revision,*lost,*lost))
                    _LOG.info('flow admission: %s lost request(s) of scene %s released for a new attempt',len(lost),scene_id)
            old=db.execute('SELECT * FROM admissions WHERE request_id=?',(request_id,)).fetchone()
            recovery=db.execute('SELECT * FROM recovery_requests WHERE project=? AND scene=? AND revision=?',
                                (pid,scene_id,revision)).fetchone()
            replaced = None
            if old:
                if (old['project'],old['scene'],old['revision'],old['prompt_hash'])!=(pid,scene_id,revision,signature):
                    raise DomainError('Идентификатор Flow уже использован для другого задания.',409)
                linked=recovery['previous_request'] if recovery and recovery['request_id']==request_id else None
                if linked is None:
                    previous = db.execute('SELECT previous_request FROM recovery_retry_permits WHERE request_id=? AND used=1',
                                          (request_id,)).fetchone()
                    linked = previous['previous_request'] if previous else None
                if linked!=recovery_of and not (recover_unknown and linked and recovery_of is None):
                    raise DomainError('Изменена связь с исходным запросом Flow.',409)
                recovery_of=linked
                if old['state']!='rate_limited':
                    return {'enabled':True,'allowed':old['state']=='reserved','state':old['state'],'recovery_of':linked}
            elif recovery and (recover_unknown or recovery_of == recovery['previous_request']):
                if scene.get('active_generation_id') or db.execute('''SELECT 1 FROM admissions
                        WHERE project=? AND scene=? AND revision=? AND state='uploaded' LIMIT 1''',
                        (pid,scene_id,revision)).fetchone():
                    return {'enabled':True,'allowed':False,'state':'uploaded'}
                previous = db.execute('SELECT state FROM admissions WHERE request_id=?',(recovery['request_id'],)).fetchone()
                permit = db.execute('SELECT 1 FROM recovery_retry_permits WHERE request_id=? AND used=0',
                                    (recovery['request_id'],)).fetchone()
                if (recovery_of in (None, recovery['previous_request']) and previous
                        and (previous['state'] in ('rate_limited','busy') or (previous['state'] == 'uncertain' and permit))):
                    replaced = (recovery['request_id'], previous['state'])
                    recovery_of = recovery['previous_request']
            if not old and recovery_of is None and recover_unknown and not recovery:
                unknown=db.execute("SELECT request_id FROM admissions WHERE project=? AND scene=? AND revision=? AND state='uncertain' LIMIT 1",
                                   (pid,scene_id,revision)).fetchone()
                if unknown:recovery_of=unknown['request_id']
            if not old and recovery_of is not None and not replaced:
                original=db.execute('SELECT project,scene,revision,state FROM admissions WHERE request_id=?',(recovery_of,)).fetchone()
                if recovery or not original or tuple(original)!=(pid,scene_id,revision,'uncertain'):
                    return {'enabled':True,'allowed':False,'state':'needs_resolution',
                            'reason':'Для этого кадра резервная генерация уже использована или исходная попытка завершена.'}
            elif not old and not replaced and db.execute("SELECT 1 FROM admissions WHERE project=? AND scene=? AND revision=? AND state='uncertain'",
                          (pid,scene_id,revision)).fetchone():
                return {'enabled':True,'allowed':False,'state':'needs_resolution',
                        'reason':'Исход прежнего запроса Flow для этого кадра ещё неизвестен.'}
            pending=self.service.google_generation_capacity(pid)['pending']
            reserved=db.execute("SELECT count(*) FROM admissions WHERE project=? AND state='reserved'",(pid,)).fetchone()[0]
            limit = DEFAULT_FLOW_IMAGE_CONCURRENCY
            if pid == adapter_project_id:
                limit = min(MAX_FLOW_IMAGE_CONCURRENCY, max(1, adapter_image_concurrency))
            if pending + reserved >= limit:
                return {'enabled':True,'allowed':False,'pending':pending,'reserved':reserved,'limit':limit,'state':'capacity_wait','reason':('Ожидается проверка предыдущих кадров.' if pending else 'Заняты разрешения незавершённых запросов Flow. Генерация не отправлена.')}
            if old:
                db.execute("UPDATE admissions SET state='reserved' WHERE request_id=?",(request_id,))
            else:
                db.execute('INSERT INTO admissions VALUES(?,?,?,?,?,?)',(request_id,pid,scene_id,revision,signature,'reserved'))
                if replaced:
                    previous_id, previous_state = replaced
                    if previous_state in ('rate_limited','busy'):
                        db.execute("UPDATE admissions SET state='superseded' WHERE request_id=?", (previous_id,))
                    else:
                        db.execute('UPDATE recovery_retry_permits SET used=1 WHERE request_id=?', (previous_id,))
                    db.execute('UPDATE recovery_requests SET request_id=? WHERE request_id=?', (request_id,previous_id))
                elif recovery_of is not None:
                    db.execute('INSERT INTO recovery_requests VALUES(?,?,?,?,?)',(pid,scene_id,revision,recovery_of,request_id))
                db.execute('INSERT INTO request_documents VALUES(?,?,?,?)', (request_id, prompt,
                    ((snapshot or {}).get('source_contract') or {}).get('hash'),
                    ((snapshot or {}).get('flow_wire') or {}).get('version')))
            db.execute('INSERT OR REPLACE INTO reservation_leases VALUES(?,?)',
                       (request_id,time.time()+RESERVATION_TTL_SECONDS))
        return {'enabled':True,'allowed':True,'state':'reserved','recovery_of':recovery_of}

    def validate(self,scene_id,request_id,*,saved=False):
        scene=self.service.scene(scene_id)
        accepted=('reserved','uncertain','uploaded','abandoned')
        # Flow sometimes reports a failure and delivers the picture afterwards.
        # A frame that still has none takes it instead of paying for another.
        if saved or not scene.get('active_generation_id'):
            accepted+=LATE_STATES
        with self.db() as db:
            row=db.execute('SELECT * FROM admissions WHERE request_id=?',(request_id,)).fetchone()
            if not row or row['scene']!=scene_id or row['project']!=scene['project_id'] or row['revision']!=scene['current_revision'] or row['state'] not in accepted:
                raise DomainError('Разрешение Flow отсутствует или устарело. Результат сохранён в мосте.',409)
            recovery=db.execute('SELECT previous_request FROM recovery_requests WHERE request_id=?',(request_id,)).fetchone()
            if not recovery:
                recovery=db.execute('SELECT previous_request FROM recovery_retry_permits WHERE request_id=? AND used=1',
                                    (request_id,)).fetchone()
            return recovery['previous_request'] if recovery else None

    def release_lost(self,project_id,scene_id,request_ids=()):
        """Forget lost attempts of a frame without a picture so it can be made anew.

        The bridge calls this once Flow has confirmed that it neither works on
        those requests nor holds their files.  A late upload is still accepted.
        """
        ids=[value for value in (request_ids if isinstance(request_ids,(list,tuple)) else ())
             if isinstance(value,str) and 1<=len(value)<=100][:50]
        scene=self.service.scene(scene_id)
        if scene['project_id']!=project_id:
            raise DomainError('Кадр принадлежит другому проекту.',409)
        if scene.get('active_generation_id'):
            return {'ok':True,'released':0,'has_image':True}
        revision=scene['current_revision']
        marks=','.join('?'*len(ids)) or 'NULL'
        with self.db() as db:
            released=db.execute(f'''UPDATE admissions SET state='abandoned'
                WHERE project=? AND scene=? AND revision=?
                  AND (state='uncertain' OR (state='reserved' AND request_id IN ({marks})))''',
                (project_id,scene_id,revision,*ids)).rowcount
            # A replacement still being generated keeps its link and its slot.
            if not db.execute("""SELECT 1 FROM admissions WHERE project=? AND scene=? AND revision=?
                                 AND state='reserved'""",(project_id,scene_id,revision)).fetchone():
                db.execute('DELETE FROM recovery_requests WHERE project=? AND scene=? AND revision=?',
                           (project_id,scene_id,revision))
        return {'ok':True,'released':released,'has_image':False}

    def finish(self,scene_id,request_id,outcome):
        self.validate(scene_id,request_id,saved=True)
        if outcome not in ('uploaded','rejected'):
            raise DomainError('Неизвестный исход Flow.',400)
        with self.db() as db:
            open_states=('reserved','uncertain')+(LATE_STATES if outcome=='uploaded' else ())
            db.execute(f"UPDATE admissions SET state=? WHERE request_id=? AND state IN ({','.join('?'*len(open_states))})",
                       (outcome,request_id,*open_states))

    def fail(self,scene_id,request_id,code):
        """Close a confirmed terminal attempt, never an unknown transport result."""
        if code not in ('ERR_GEN_FAILED','COMPOSITION_REJECTED','FLOW_SERVICE_UNAVAILABLE',
                        'ERR_UNSUPPORTED_MODEL','ERR_TOO_MANY_REFS','FLOW_BUSY','PREFLIGHT_REJECTED','NOT_SENT','RESULT_UNKNOWN','FLOW_RATE_LIMIT'):
            raise DomainError('Неизвестный подтверждённый отказ Flow.',400)
        scene=self.service.scene(scene_id)
        with self.db() as db:
            row=db.execute('SELECT * FROM admissions WHERE request_id=?',(request_id,)).fetchone()
            # An attempt may have failed before reserving, or with the queue
            # disabled. Acknowledge absence without creating a reservation.
            if not row:
                return {'ok':True,'state':'not_reserved'}
            # Closing a confirmed old revision is safe; it must not strand a
            # slot merely because the user has since edited this scene.
            if row['scene']!=scene_id or row['project']!=scene['project_id']:
                raise DomainError('Разрешение Flow принадлежит другому заданию.',409)
            if code == 'FLOW_RATE_LIMIT':
                db.execute("UPDATE admissions SET state='rate_limited' WHERE request_id=? AND state='reserved'",(request_id,))
                return {'ok':True,'state':'rate_limited' if row['state']=='reserved' else row['state']}
            if code == 'FLOW_BUSY':
                # The adapter declined before generation. Keep the exact
                # acknowledgement and release the slot for a fresh request ID.
                db.execute("UPDATE admissions SET state='busy' WHERE request_id=? AND state IN ('reserved','uncertain')",(request_id,))
                return {'ok':True,'state':'busy' if row['state'] in ('reserved','uncertain') else row['state']}
            if code == 'RESULT_UNKNOWN':
                db.execute("UPDATE admissions SET state='uncertain' WHERE request_id=? AND state='reserved'",(request_id,))
                return {'ok':True,'state':'uncertain' if row['state']=='reserved' else row['state']}
            if row['state'] not in ('reserved','uncertain','failed','rejected'):
                raise DomainError('Попытка Flow уже завершена другим результатом.',409)
            db.execute("UPDATE admissions SET state='failed' WHERE request_id=? AND state IN ('reserved','uncertain')",(request_id,))
        return {'ok':True,'state':'failed' if row['state'] in ('reserved','uncertain') else row['state']}
