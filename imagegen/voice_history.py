"""Read the persisted voice-first record independently of its old worker."""
import hashlib
import json


def public_voice_workflow(row):
    if not row:
        return None
    row = dict(row)
    row['options'] = json.loads(row.pop('options_json'))
    row['result'] = json.loads(row.pop('result_json'))
    return row


VOICE_FIRST_DISABLED = (
    'Разбор по готовой озвучке отключён. Разберите сценарий, затем добавьте озвучку в монтаже.'
)


def get_voice_workflow(service, project_id):
    service.project(project_id)
    return public_voice_workflow(service.db.one(
        'SELECT * FROM voice_workflows WHERE project_id=?', (project_id,)
    ))


def historical_narration_text(service, project_id):
    from .voice_source import link_destinations, narration_text

    story = service.project(project_id)['story']
    return {'text': narration_text(story), 'source_sha256': hashlib.sha256(story.encode()).hexdigest(),
            'link_count': len(link_destinations(story))}
