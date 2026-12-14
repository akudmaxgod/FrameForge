"""Shared test fixtures (kept separate from test_app.py, which imports legacy provider code)."""
import io

from PIL import Image


def analysis(count=2, characters=True):
    names = ['Ada', 'Ben'] if characters else []
    return {'world': 'Space station', 'characters': [
        {'name': name, 'description': 'Distinct character ' + name, 'wardrobe': {}} for name in names],
        'scenes': [{'beat': f'Event {i}', 'source_quote': f'Event {i}.', 'characters': names,
                    'wardrobe': {}, 'location': 'Station', 'time': 'Day', 'shot': 'Wide',
                    'continuity_before': 'Ada holds compass', 'continuity_after': 'Ben holds compass'}
                   for i in range(count)]}


def project_with_rendered_scene(service, scene_count=1, variants=1):
    """Plain (profile-less) project whose scenes already have rendered stills.

    Returns (project_id, scene_ids, last_generation_id_per_scene)."""
    project = service.create_project({
        "title": "Контрольный город", "story": "Древний город возвышался над равниной.",
        "style": "documentary", "mode": "objects"})
    scene_template = {
        "beat": "Древний город возвышается над равниной.",
        "source_quote": "Древний город возвышался над равниной.",
        "location": "Контрольный город", "time": "День", "shot": "Wide",
        "characters": [], "wardrobe": {}, "props": [], "visible_people": 0}
    analysis_data = {
        "world": "Древняя равнина", "characters": [], "locations": [], "props": [],
        "scenes": [dict(scene_template, shot=f"Wide documentary shot {i + 1}") for i in range(scene_count)]}
    service.import_analysis(project["id"], analysis_data, project["version"])
    scenes = service.detail(project["id"])["scenes"]
    generation_ids = []
    for index, scene in enumerate(scenes):
        for variant in range(variants):
            image = io.BytesIO()
            Image.new("RGB", (1280, 720), (124 + index, 94 + variant, 61)).save(image, format="PNG")
            uploaded = service.upload_scene_image(scene["id"], image.getvalue())
        generation_ids.append(uploaded["generation_id"])
    return project["id"], [scene["id"] for scene in scenes], generation_ids


def png(width=1024, height=576):
    result = io.BytesIO()
    Image.new('RGB', (width, height), '#526880').save(result, format='PNG')
    return result.getvalue()
