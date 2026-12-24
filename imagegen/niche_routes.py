"""HTTP routes for niche research."""
from .domain import DomainError
from .voice_routes import VoiceMedia


def dispatch_niches(jobs, method, path, data):
    tail = path.removeprefix('/api/niches/')
    if method == 'GET':
        if tail == 'settings':
            return jobs.configured()
        if tail == 'history':
            return {'jobs': jobs.history()}
        if tail == 'watch':
            return jobs.watch.list()
        if tail.startswith('preview/'):
            return VoiceMedia(jobs.preview(tail.removeprefix('preview/')), 'image/jpeg')
    if tail == 'search' and method == 'POST':
        return jobs.start(data)
    if method == 'POST':
        if tail == 'suggest':
            return jobs.suggest(data)
        if tail == 'watch/add':
            return jobs.watch.add(data)
        if tail == 'watch/remove':
            return jobs.watch.remove(data)
        if tail == 'watch/refresh':
            return jobs.watch.refresh()
        if tail == 'settings/check':
            return jobs.save_key(data)
        if tail == 'settings/remove':
            return jobs.remove_key()
    parts = tail.split('/')
    if parts[0] == 'jobs' and len(parts) in (2, 3):
        job = parts[1]
        if len(parts) == 2 and method == 'GET':
            return jobs.status(job)
        if method == 'POST' and len(parts) == 3:
            action = {'cancel': jobs.cancel, 'repeat': jobs.repeat, 'open-folder': jobs.open_folder,
                      'clear-log': jobs.clear_log}.get(parts[2])
            if action:
                return action(job)
        if parts[2:] == ['export.xlsx'] and method == 'GET':
            return VoiceMedia(jobs.export(job), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                              {'Content-Disposition': 'attachment; filename="niches.xlsx"'})
    raise DomainError('Не найдено.', 404)
