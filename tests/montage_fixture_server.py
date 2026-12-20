"""Isolated montage fixture; never opens the user's database."""
import base64
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests import test_veo_animation
from tests.test_montage import wav
from imagegen.server import make_server
fixture=test_veo_animation.TestVeoAnimationPlan();fixture.setUp()
if '--tools' in sys.argv:
    from tests.test_montage_voice_fit import audio_bytes
    from imagegen.voice_alignment import reference_words

    places = ('Башня Ивы', 'Долина Тумана', 'Мост Ветра')
    quotes = [place + ' встречает путников на рассвете.' for place in places]
    story = ' '.join(quotes)
    project = fixture.service.create_project({'title': 'Проверка монтажа', 'story': story, 'style': 'Cinematic'})
    pid = project['id']
    fixture.service.import_analysis(pid, {
        'characters': [],
        'locations': [{'name': place, 'description': 'Место действия'} for place in places],
        'scenes': [{'beat': quote, 'source_quote': quote, 'location': place, 'location_ref': place,
                    'shot': 'Общий план', 'characters': []} for place, quote in zip(places, quotes)],
    }, project['version'])
    fixture._upload_scene_images(pid)
    edit = fixture.service.editing.sync(pid, {'expected_revision': 0, 'add_only': True})
    for clip in edit['document']['clips']:
        clip['trim_out_ms'] = 8500
    fixture.service.editing.save(pid, {'expected_revision': 0, 'document': edit['document']})
    voice = fixture.service.root / 'voice.wav'
    voice.write_bytes(audio_bytes(24))
    words = []
    for index, quote in enumerate(quotes):
        for step, token in enumerate(reference_words(quote)):
            start = index * 8 + .2 + step * 1.25
            words.append({'word': token['text'], 'start': start, 'end': start + .9, 'probability': .99})

    def recognize(_pid, _job, _snapshot, cancel):
        if cancel.wait(1.2):
            raise InterruptedError
        return {'audio_duration': 24, 'model': 'test-fixture', 'segments': [{'words': words}]}

    fixture.app.montage_voice_fit.recognize = recognize
elif '--voice-first' in sys.argv:
    # Ready scene images, an empty timeline and a chosen voice: entering the
    # montage must add the scenes first and only then ask about fitting.
    from tests.test_montage_voice_fit import audio_bytes
    from imagegen.voice_generation import VoiceGeneration
    pid=fixture._create_sample_project(3)
    fixture._upload_scene_images(pid)
    staged=fixture.service.root/'staged-voice.wav';staged.write_bytes(audio_bytes(12))
    imported=fixture.service.editing.import_audio_file(pid,staged,'voice.wav')
    VoiceGeneration(fixture.service).select(pid,imported['asset_id'])
    voice=fixture.service.root/'voice.wav';voice.write_bytes(wav())
else:
    pid=fixture._create_sample_project(3)
    fixture._upload_scene_images(pid)
    for scene in fixture.service.detail(pid)['scenes']:
        fixture.service.import_scene_video(scene['id'],fixture._create_valid_mp4(width=160,height=90,duration=1),filename='clip.mp4')
    voice=fixture.service.root/'voice.wav';voice.write_bytes(wav())
server=make_server(fixture.app,port=0)
print(f'READY http://127.0.0.1:{server.server_port} {pid} {voice}',flush=True)
try:server.serve_forever()
finally:server.server_close();fixture.tearDown()
