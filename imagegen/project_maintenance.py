"""Recoverable project removal and an explicit allowlist of derived caches."""
import hashlib
import json
import os
import stat
import time
from pathlib import Path
from .db import now
from .domain import DomainError

CACHES=(
    ('semantic','Смысловые расчёты','montage-voice-fit/semantic-cache'),
    ('montage_asr','Распознавание для монтажа','montage-voice-fit/asr'),
    ('voice_asr','Кэш распознавания речи','voice/asr'),
    ('analysis','Кэш анализатора сценария','nvidia_analysis_cache'),
    ('detector','Временные изображения проверок','detector-inputs'),
)
GENERATION_STATES=('queued','preparing','submitted','running','saving','reconciling','waiting_prompt','blocked_prompt')

def reparse(path):
    info=path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info,'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',1024))

class ProjectMaintenance:
    def __init__(self,app):
        self.app=app;self.service=app.service;self.db=self.service.db;self.root=self.service.root.resolve()

    def busy(self,pid=None):
        suffix=' AND project_id=?' if pid else ''
        args=(pid,) if pid else ()
        # In Flow mode, an idle external image queue is not a running cache
        # writer. The live bridge check below still blocks real generation.
        idle_flow=" AND NOT (state='queued' AND purpose IN ('scene','character','location','prop'))" if pid is None and self.service.settings().get('image_backend')=='flow' else ''
        if self.db.one('SELECT id FROM generations WHERE state IN ('+','.join('?' for _ in GENERATION_STATES)+')'+suffix+idle_flow+' LIMIT 1',(*GENERATION_STATES,*args)):
            return 'Есть незавершённая генерация. Дождитесь её завершения или отмените очередь.'
        if self.db.one("SELECT id FROM edit_exports WHERE status IN ('queued','running')"+suffix+' LIMIT 1',args):return 'Идёт экспорт видео. Дождитесь его завершения или отмените экспорт.'
        with self.app.montage_voice_fit.lock:
            if any(pid is None or project==pid for project,event in self.app.montage_voice_fit.running.values()):return 'Сейчас рассчитывается подгонка монтажа. Дождитесь результата или отмените расчёт.'
        from .flow_queue import all_lanes
        for bridge in all_lanes(self.app):
            if bridge.get('running') and time.time()-bridge.get('last_seen',0)<90 and (pid is None or bridge.get('project_id')==pid):return 'В Flow выполняется задание. Сначала остановите очередь и дождитесь сохранения результата.'
        return None

    def list_projects(self):
        rows=self.db.all('''SELECT p.id,p.title,p.created_at,
            (SELECT COUNT(*) FROM scenes s WHERE s.project_id=p.id) AS scene_count,
            (SELECT COUNT(*) FROM assets a WHERE a.project_id=p.id) AS media_count
            FROM projects p
            ORDER BY p.created_at DESC''')
        return {'projects':rows,'trash':[]}

    def delete_project(self,pid,data=None):
        data = data or {}
        row=self.db.one('SELECT id,title FROM projects WHERE id=?',(pid,))
        if not row:
            return {'project_id':pid,'deleted':True,'freed_bytes':0,'deleted_files':0}

        # The database goes first and in one step: if it is busy or fails, nothing is
        # lost and the project can be deleted again. Files left behind after that
        # are only wasted space.
        paths=self._project_files(pid)
        self._delete_rows(pid)
        self._forget_running_work(pid)
        freed_bytes,deleted_files,failed_files=self._delete_files(pid,paths)
        return {'project_id':pid,'deleted':True,'freed_bytes':freed_bytes,'deleted_files':deleted_files,'failed_files':failed_files}

    def _project_files(self,pid):
        """Files the database knows, wherever they are; the folders of the project are cleaned as a whole."""
        paths={row['path'] for row in self.db.all('SELECT path FROM assets WHERE project_id=?',(pid,))}
        for row in self.db.all('SELECT file_path,thumbnail_path FROM media_library_items WHERE project_id=?',(pid,)):
            paths|={row['file_path'],row['thumbnail_path']}
        paths|={row['srt_path'] for row in self.db.all('SELECT srt_path FROM voice_jobs WHERE project_id=?',(pid,))}
        paths|={'metadata/'+row['id']+'.json' for row in self.db.all('SELECT id FROM generations WHERE project_id=?',(pid,))}
        return {path for path in paths if path}

    def _delete_rows(self,pid):
        conn=self.db.connect()
        try:
            conn.execute('PRAGMA foreign_keys=OFF')
            conn.execute('BEGIN IMMEDIATE')
            # Rows that know the project only through their parent.
            for table,parent in (('reviews','generation_id IN (SELECT id FROM generations'),
                                 ('editorial_scene_applications','scene_id IN (SELECT id FROM scenes'),
                                 ('scene_revisions','scene_id IN (SELECT id FROM scenes'),
                                 ('scene_fidelity_runs','scene_id IN (SELECT id FROM scenes'),
                                 ('material_search_candidates','job_id IN (SELECT id FROM material_search_jobs'),
                                 ('material_search_requirements','plan_id IN (SELECT id FROM material_search_plans')):
                conn.execute(f'DELETE FROM {table} WHERE {parent} WHERE project_id=?)',(pid,))
            # Everything else is found by its column, so a new table is not forgotten.
            tables=[row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
                    if any(column[1]=='project_id' for column in conn.execute(f'PRAGMA table_info("{row[0]}")'))]
            # Triggers write into the revision table while the other rows disappear: it is the last one.
            tables.sort(key=lambda name:name=='flow_manifest_revisions')
            conn.execute('DELETE FROM projects WHERE id=?',(pid,))
            for table in tables:
                conn.execute(f'DELETE FROM "{table}" WHERE project_id=?',(pid,))
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _forget_running_work(self,pid):
        try:
            with self.app.montage_voice_fit.lock:
                for k in list(self.app.montage_voice_fit.running.keys()):
                    if self.app.montage_voice_fit.running.get(k) == pid:
                        del self.app.montage_voice_fit.running[k]
        except Exception:
            pass
        if getattr(self.service,'active_project_id',None)==pid:
            self.service.active_project_id=None
        with self.app.flow_bridge_v1_lock:
            from .flow_queue import all_lanes
            for bridge in all_lanes(self.app):
                if bridge.get('project_id')==pid:
                    bridge.update(project_id=None,command=None,running=False)
            if getattr(self.app,'flow_queue',None):
                self.app.flow_queue.forget_project(self.app,pid)

    def _delete_files(self,pid,paths):
        # The project is already gone from the database: what is listed there now belongs to others.
        used={(self.root/row['path']).resolve() for row in self.db.all("""SELECT path FROM assets WHERE path IS NOT NULL
            UNION SELECT file_path FROM media_library_items UNION SELECT thumbnail_path FROM media_library_items WHERE thumbnail_path!=''""")}
        freed=deleted=failed=0
        folders=[folder for parent in ('projects','assets','outputs/media_library','voice')
                 if (folder:=self.root/parent/pid).is_dir() and not reparse(folder) and folder.resolve().parent==(self.root/parent).resolve()]
        files=[self.root/path for path in paths]+[Path(parent)/name for folder in folders for parent,_,names in os.walk(folder) for name in names]
        for path in files:
            try:
                target=path.resolve()
                if target in used or not target.is_relative_to(self.root) or not target.is_file():
                    continue
                size=target.stat().st_size
                target.unlink()
                freed+=size;deleted+=1
            except OSError:
                failed+=1
        for folder in folders:
            for parent,_,_ in os.walk(folder,topdown=False):
                try:
                    os.rmdir(parent)
                except OSError:
                    pass  # Something of another project or a file in use is still inside.
        return freed,deleted,failed

    def delete_all_projects(self,data=None):
        data = data or {}
        rows = self.db.all('SELECT id FROM projects')
        total_freed = 0
        total_files = 0
        deleted_count = 0
        for r in rows:
            res = self.delete_project(r['id'], {'confirm': True})
            total_freed += res.get('freed_bytes', 0)
            total_files += res.get('deleted_files', 0)
            deleted_count += 1
        return {'deleted_count': deleted_count, 'freed_bytes': total_freed, 'deleted_files': total_files}

    def trash(self,pid,data=None):
        return self.delete_project(pid,data or {'confirm':True})

    def restore(self,pid):
        return {'project_id':pid,'restored':False,'message':'Корзина отключена. Проекты удаляются навсегда.'}

    def _inventory(self):
        groups=[];files=[]
        protected={(self.root/row['path']).resolve() for row in self.db.all('SELECT path FROM assets WHERE path IS NOT NULL')}
        for key,label,relative in CACHES:
            directory=self.root/relative
            group={'id':key,'label':label,'bytes':0,'files':0,'skipped':0};groups.append(group)
            if not directory.exists():continue
            if reparse(directory) or not directory.resolve().is_relative_to(self.root):group['skipped']+=1;continue
            for parent,dirs,names in os.walk(directory,topdown=True,followlinks=False):
                safe=[]
                for name in dirs:
                    child=Path(parent)/name
                    if reparse(child) or not child.resolve().is_relative_to(directory.resolve()):group['skipped']+=1
                    else:safe.append(name)
                dirs[:]=safe
                for name in names:
                    path=Path(parent)/name
                    if reparse(path) or not path.resolve().is_relative_to(directory.resolve()):group['skipped']+=1;continue
                    if path.resolve() in protected:group['skipped']+=1;continue
                    info=path.stat()
                    if not stat.S_ISREG(info.st_mode):group['skipped']+=1;continue
                    row={'group':key,'relative':path.relative_to(self.root).as_posix(),'bytes':info.st_size,'mtime_ns':info.st_mtime_ns}
                    files.append(row);group['bytes']+=info.st_size;group['files']+=1
        files.sort(key=lambda row:row['relative'])
        token=hashlib.sha256(json.dumps(files,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        return groups,files,token

    def cache_info(self):
        groups,files,token=self._inventory()
        return {'groups':groups,'bytes':sum(g['bytes'] for g in groups),'files':len(files),'token':token,'busy':self.busy()}

    def clear_cache(self,data):
        if data.get('confirm') is not True:raise DomainError('Подтвердите очистку выбранного кэша.')
        selected=data.get('groups')
        allowed={key for key,label,path in CACHES}
        if not isinstance(selected,list) or not selected or any(not isinstance(k,str) or k not in allowed for k in selected):raise DomainError('Выберите доступные категории кэша.')
        reason=self.busy()
        if reason:raise DomainError(reason,409)
        groups,files,token=self._inventory()
        if data.get('expected_token')!=token:raise DomainError('Состав кэша изменился. Обновите оценку перед очисткой.',409)
        removed=0;size=0;failed=0
        roots={key:(self.root/path).resolve() for key,label,path in CACHES}
        for row in files:
            if row['group'] not in selected:continue
            path=self.root/row['relative'];boundary=roots[row['group']]
            # Check containment and reparse status immediately before unlink.
            # No project directory is recursively deleted or moved.
            try:
                if not path.resolve().is_relative_to(boundary) or not boundary.is_relative_to(self.root):raise DomainError('Недопустимый путь кэша.')
                cursor=path
                while cursor!=self.root:
                    if reparse(cursor):raise DomainError('Путь кэша заменён ссылкой. Обновите оценку.',409)
                    cursor=cursor.parent
                info=path.stat()
                if info.st_size!=row['bytes'] or info.st_mtime_ns!=row['mtime_ns']:raise DomainError('Файл кэша изменился. Повторите очистку.',409)
                path.unlink();removed+=1;size+=row['bytes']
            except FileNotFoundError:continue
            except (PermissionError,OSError):failed+=1
        self.service.editing._media_cache.clear();self.service.editing._image_cache.clear()
        return {'removed_files':removed,'removed_bytes':size,'failed_files':failed,'remaining':self.cache_info()}
