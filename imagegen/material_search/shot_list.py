"""A list of places which need footage, written so that Claude with the Envato connector can pick files by it.

Mirage itself cannot enter Envato: the person picks and downloads there and brings the files back by hand.
"""
import json
import math

from ..domain import DomainError

KIND = {'video': 'видео', 'photo': 'фото', 'any': 'видео или фото'}


def _clock(ms):
    seconds = max(0, round(ms / 1000))
    return f'{seconds // 60}:{seconds % 60:02d}'


def shot_list(service, project_id, plan_id, everything=False):
    plan = service.material_search.get_plan(project_id, plan_id)
    wanted = (plan.get('options') or {}).get('ai_stock_places')
    if not isinstance(wanted, dict):
        raise DomainError('Сначала запустите подбор вставок: список составляется по его запросам.', 409)
    found = {row['requirement_id'] for row in service.db.all(
        "SELECT DISTINCT c.requirement_id FROM material_search_candidates c JOIN material_search_jobs j ON j.id=c.job_id "
        "WHERE j.project_id=? AND j.plan_id=? AND c.semantic_status<>'rejected'", (project_id, plan_id))}
    size = (service.editing.get(project_id)['document'].get('export_settings') or {})
    tall = (size.get('height') or 1080) > (size.get('width') or 1920)
    places = []
    for row in sorted(plan['requirements'], key=lambda row: row.get('start_ms') or 0):
        queries = (row.get('user_queries') or row.get('effective_queries') or [])[:2]
        if row['id'] not in wanted or not queries or (row['id'] in found and not everything):
            continue
        start, end = row.get('start_ms') or 0, row.get('end_ms') or (row.get('start_ms') or 0) + (row.get('duration_ms') or 0)
        places.append({'time': f'{_clock(start)}–{_clock(end)}', 'seconds': max(1, math.ceil((end - start) / 1000)),
                       'media': KIND.get(wanted[row['id']], KIND['any']), 'quote': ' '.join((row.get('quote') or '').split())[:240],
                       'queries': queries, 'avoid': (row.get('forbidden_substitutions') or [])[:5]})
    if not places:
        return {'places': 0, 'text': ''}
    title = service.project(project_id)['title']
    lines = [f'Подбери на Envato материалы для вставок в ролик «{title}».',
             'Для каждого места найди и покажи 3 подходящих варианта. Посмотри на сами картинки, а не только на названия. '
             'Ничего не скачивай, пока я не выберу.',
             f'Кадр {"вертикальный 9:16" if tall else "горизонтальный 16:9"}, без надписей и водяных знаков. '
             'Видео не короче указанного времени.', '']
    for n, place in enumerate(places, 1):
        lines += [f'{n}. {place["time"]}, {place["seconds"]} с, {place["media"]}', f'   Фраза: «{place["quote"]}»',
                  f'   Искать: {"; ".join(place["queries"])}']
        if place['avoid']:
            lines.append(f'   Не должно быть: {", ".join(place["avoid"])}')
    lines += ['', 'Когда я выберу, скачай эти файлы и напиши, какой файл к какому номеру относится.']
    return {'places': len(places), 'text': '\n'.join(lines)}
