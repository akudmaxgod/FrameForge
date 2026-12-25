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
        if tail == 'explore':
            return jobs.explorer.choices()
        if tail == 'channels':
            return jobs.catalog.list()
        if tail.startswith('markets/'):
            return jobs.markets.show(tail.removeprefix('markets/'))
        if tail.startswith('style/'):
            parts = tail.split('/')
            if len(parts) == 2:
                return jobs.studies.show(parts[1])
            if len(parts) == 3 and parts[2] == 'compare':
                return jobs.studies.compare(parts[1])
            if len(parts) == 4 and parts[3] == 'text':
                return jobs.studies.text(parts[1], parts[2])
            if len(parts) == 4:
                return VoiceMedia(jobs.studies.frame(*parts[1:]), 'image/jpeg')
        if tail.startswith('preview/'):
            return VoiceMedia(jobs.preview(tail.removeprefix('preview/')), 'image/jpeg')
    if tail == 'search' and method == 'POST':
        return jobs.start(data)
    if method == 'POST':
        if tail == 'suggest':
            return jobs.suggest(data)
        if tail == 'translate':
            return jobs.translate(data)
        if tail == 'explore':
            return jobs.explore(data)
        if tail == 'style':
            return jobs.study(data)
        if tail in ('style/keep', 'style/profile', 'style/topics', 'style/script', 'style/review'):
            return getattr(jobs.studies, tail.removeprefix('style/'))(data)
        if tail == 'style/profile-remove':
            return jobs.studies.forget_profile(data)
        if tail == 'style/remove':
            return jobs.studies.remove(data)
        if tail == 'markets':
            return jobs.check_markets(data)
        if tail == 'markets/niche':
            return jobs.markets.niche(data)
        if tail == 'channels/describe':
            return jobs.catalog.describe((data or {}).get('search'))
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
                      'clear-log': jobs.clear_log, 'translate': jobs.translate_titles}.get(parts[2])
            if action:
                return action(job)
        if parts[2:] == ['export.xlsx'] and method == 'GET':
            return VoiceMedia(jobs.export(job), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                              {'Content-Disposition': 'attachment; filename="niches.xlsx"'})
    raise DomainError('Не найдено.', 404)
