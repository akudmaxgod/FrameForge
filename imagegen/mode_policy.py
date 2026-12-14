"""Single source of truth for persistent reference kinds by story mode."""
KINDS = {
    'characters': frozenset(('character','location','prop')),
    'dynamic': frozenset(('character',)),
    'illustration': frozenset(),
    'objects': frozenset(('character','location','prop')),
}

def allows(project, kind):
    if project.get('visual_format')=='science_atlas':return kind=='prop'
    return kind in KINDS.get(project.get('mode','characters'), KINDS['characters'])

def requires_scene_portraits(project):
    return allows(project, 'character') and project.get('mode') != 'objects'


def staged_object_references(project):
    channel = project.get('channel_profile') or {}
    return (project.get('mode') == 'objects' and project.get('visual_format') != 'science_atlas'
            and channel.get('profile_type') != 'forgotten_cities')


def missing_flow_references(project):
    if not staged_object_references(project):
        return []
    return [row['name'] for row in project.get('flow_reference_requirements', []) if not row['ready']]


def flow_reference_preparation_message(names):
    return ('Сначала подготовьте эталоны в FrameForge кнопкой «Подготовить эталоны во Flow». '
            'Если варианты уже готовы, в FrameForge нажмите «Закрепить эталоны и запустить сцены». '
            'Требуют подготовки или закрепления: ' + ', '.join(names))


def filter_references(project, references):
    result=[]
    for ref in references:
        kind = 'location' if ref.get('location_id') or ref.get('role')=='environment' else 'prop' if ref.get('prop_id') or ref.get('role')=='prop' else 'character' if ref.get('character_id') or ref.get('role')=='portrait' else None
        if kind is None or allows(project,kind):result.append(ref)
    return result
