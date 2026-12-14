"""Revision tokens for the read-only Flow manifest cache."""

from threading import RLock


def install(connection):
    connection.execute('''CREATE TABLE IF NOT EXISTS flow_manifest_revisions (
        project_id TEXT PRIMARY KEY, content INTEGER NOT NULL DEFAULT 0,
        progress INTEGER NOT NULL DEFAULT 0
    )''')
    for table in ('projects', 'characters', 'locations', 'props', 'scenes', 'project_trash',
                  'generations', 'batches', 'assets'):
        key = 'id' if table == 'projects' else 'project_id'
        for action in ('INSERT', 'DELETE', 'UPDATE'):
            row = 'OLD' if action == 'DELETE' else 'NEW'
            column = 'content' if table in ('projects', 'characters', 'locations', 'props', 'scenes', 'project_trash') else 'progress'
            clause = action
            condition = ''
            if table == 'scenes' and action == 'UPDATE':
                clause = 'UPDATE OF current_revision, position'
                condition = 'AND (NEW.current_revision IS NOT OLD.current_revision OR NEW.position IS NOT OLD.position)'
            if table == 'generations':
                if action == 'UPDATE':
                    clause = 'UPDATE OF state, asset_id, cancel_requested, snapshot'
                    condition = '''AND (NEW.state IS NOT OLD.state OR NEW.asset_id IS NOT OLD.asset_id
                                   OR NEW.cancel_requested IS NOT OLD.cancel_requested OR NEW.snapshot IS NOT OLD.snapshot)'''
                # Casting jobs feed both the reference stage and static manifest contents.
                column = 'progress'
            if table == 'batches' and action == 'UPDATE':
                clause = 'UPDATE OF state'
                condition = 'AND NEW.state IS NOT OLD.state'
            if table == 'assets' and action == 'UPDATE':
                clause = 'UPDATE OF path, sha256'
                condition = 'AND (NEW.path IS NOT OLD.path OR NEW.sha256 IS NOT OLD.sha256)'
            connection.execute(f'''CREATE TRIGGER IF NOT EXISTS ff_manifest_{table}_{action.lower()}
                AFTER {clause} ON {table} WHEN {row}.{key} IS NOT NULL {condition}
                BEGIN
                    INSERT INTO flow_manifest_revisions(project_id,{column}) VALUES ({row}.{key},1)
                    ON CONFLICT(project_id) DO UPDATE SET {column}={column}+1;
                END''')
    connection.execute('''CREATE TRIGGER IF NOT EXISTS ff_manifest_revision_data
        AFTER UPDATE OF data ON scene_revisions WHEN NEW.data IS NOT OLD.data
        BEGIN
            INSERT INTO flow_manifest_revisions(project_id,content)
            SELECT s.project_id,1 FROM scenes s WHERE s.id=NEW.scene_id AND s.current_revision=NEW.revision
            ON CONFLICT(project_id) DO UPDATE SET content=content+1;
        END''')
    connection.execute('''CREATE TRIGGER IF NOT EXISTS ff_manifest_scenes_progress
        AFTER UPDATE OF active_generation_id, video_asset_id ON scenes
        WHEN NEW.active_generation_id IS NOT OLD.active_generation_id OR NEW.video_asset_id IS NOT OLD.video_asset_id
        BEGIN
            INSERT INTO flow_manifest_revisions(project_id,progress) VALUES (NEW.project_id,1)
            ON CONFLICT(project_id) DO UPDATE SET progress=progress+1;
        END''')


def revisions(service, project_id):
    row = service.db.one('''SELECT COALESCE(r.content, 0) AS content,
        COALESCE(r.progress, 0) AS progress FROM projects p
        LEFT JOIN flow_manifest_revisions r ON r.project_id=p.id
        WHERE p.id=? AND NOT EXISTS (SELECT 1 FROM project_trash t WHERE t.project_id=p.id)''', (project_id,))
    if row is None:
        return None
    try:
        stat = service.config_path.stat()
        settings = stat.st_mtime_ns, stat.st_size
    except FileNotFoundError:
        settings = None
    return (project_id, row['content'], settings), row['progress']


class ManifestCache:
    def __init__(self):
        self.lock = RLock()
        self.key = None
        self.episode = {}
        self.detail = None
        self.frames = {}
        self.responses = {}
        self.items = {}
        self.progress = None

    def reset(self, key):
        if self.key != key:
            self.key = key
            self.episode = {}
            self.detail = None
            self.frames = {}
            self.responses = {}
            self.items = {}
            self.progress = None


def live_scenes(service, project_id):
    rows = service.db.all('''SELECT s.id,s.active_generation_id,s.video_asset_id,
        g.asset_id AS image_asset_id,g.scene_revision AS image_revision,a.path AS image_path,
        g.state AS image_state,
        CASE WHEN json_valid(g.snapshot) THEN json_extract(g.snapshot,'$.flow_episode_anchor') END AS episode_anchor,
        EXISTS(SELECT 1 FROM generations pending WHERE pending.scene_id=s.id
            AND pending.scene_revision=s.current_revision AND pending.cancel_requested=0
            AND pending.state IN ('queued','preparing','submitted','running','saving','reconciling')) AS anchor_pending,
        q.id AS pending_id, EXISTS (
            SELECT 1 FROM generations review WHERE review.scene_id=s.id AND review.scene_revision=s.current_revision
                AND review.state='queued' AND review.cancel_requested=0
                AND CASE WHEN json_valid(review.snapshot) THEN json_extract(review.snapshot,'$.plan_review_wait') END IS NOT NULL
        ) AS plan_wait
        FROM scenes s
        LEFT JOIN generations g ON g.id=s.active_generation_id
        LEFT JOIN assets a ON a.id=g.asset_id
        LEFT JOIN generations q ON q.id=(
            SELECT pending.id FROM generations pending LEFT JOIN batches b ON b.id=pending.batch_id
            WHERE pending.scene_id=s.id AND pending.scene_revision=s.current_revision AND pending.state='queued'
                AND pending.cancel_requested=0 AND (pending.batch_id IS NULL OR b.state='running')
            ORDER BY pending.created_at DESC,pending.rowid DESC LIMIT 1
        )
        WHERE s.project_id=?''', (project_id,))
    return {row['id']: row for row in rows}


def asset_hashes(service, project_id, reference_ids):
    import json

    rows = service.db.all('''SELECT a.sha256 FROM scenes s JOIN assets a ON a.generation_id=s.active_generation_id
        WHERE s.project_id=?
        UNION SELECT a.sha256 FROM json_each(?) ref JOIN assets a ON a.id=ref.value''',
        (project_id, json.dumps(reference_ids)))
    return [row['sha256'] for row in rows if row['sha256']]
