"""«I do not know what to make»: format x theme x language -> queries -> channels that have just taken off."""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, List

from pydantic import BaseModel, ConfigDict

from ..db import dump, now
from ..domain import DomainError
from .breakout import find_breakout
from .formats import FORMATS, THEMES
from .languages import LANGUAGES
from .markets import clean_queries
from .microniches import find_sellers, label_rows, make_scout, unlabelled
from .niche_finder import Rules, is_foreign, is_fresh
from .translation import reason
from .verdict import HIT_VIEWS, MAX_COST_USD, Topic
from .watch import describe
from .youtube import (Channel, QuotaExceeded, SearchUnavailable, YouTubeAPI, api_enrich_all, restore_titles, search,
                      web_enrich)

MAX_COMBOS = 6         # format x theme x language in one run: about six minutes without a YouTube key
QUERIES = 4
AGES = (90, 180, 365)  # days: how new a channel has to be
PER_QUERY = 30
FEW_CHANNELS = 10      # a month that gave fewer channels is completed by a year
MIN_MINUTES = 8        # shorter videos are another kind of channel
WORKERS = 6
ANY = ''               # any theme

SEEDS_SYSTEM = (
    f'Ты придумываешь запросы для поиска YouTube, чтобы найти новые каналы заданного вида. На входе пронумерованные '
    f'задания: format — как подан рассказ, theme — о чём ролики, language — язык. Для каждого задания напиши '
    f'{QUERIES} разных запроса на этом языке: 2-5 слов, как их набирает обычный зритель, для которого язык родной. '
    'Запрос должен вести к длинным роликам именно такого формата и темы: не к играм, музыке, школьным урокам, '
    'новостям дня и рекламе. Бери разные стороны темы, а не одно и то же другими словами. Если theme — «любая», '
    'возьми для каждого запроса свою тему. Без названия формата как термина, без годов, кавычек и слова YouTube. '
    'Верни JSON {"queries":{"номер":["запрос"]}}.'
)


class _Seeds(BaseModel):
    model_config = ConfigDict(extra='ignore')
    queries: Dict[int, List[str]]


def write_seeds(sdk, combos):
    """({(format, theme, language): [query]}, cost_usd); a combination may be missing from the answer."""
    from ..material_search.ai_stock import ask_json
    tasks = {n: {'format': form, 'theme': theme or 'любая', 'language': LANGUAGES[code].name}
             for n, (form, theme, code) in enumerate(combos)}
    reply, usage = ask_json(sdk, SEEDS_SYSTEM, {'tasks': tasks}, _Seeds, max_tokens=2500)
    ready = {}
    for n, lines in reply.queries.items():
        if not 0 <= n < len(combos):
            continue
        lines = clean_queries(lines, combos[n][2], QUERIES)
        if len(lines) >= 2:
            ready[combos[n]] = lines
    return ready, usage['cost_usd']


def title_of(form, theme):
    return form[0].upper() + form[1:] + (' · ' + theme if theme else '')


class Explorer:
    def __init__(self, service, catalog):
        self.service, self.db, self.catalog = service, service.db, catalog

    def choices(self):
        from ..material_search.ai_stock import api_key
        return {'formats': FORMATS, 'themes': THEMES, 'ages': AGES, 'limit': MAX_COMBOS, 'queries': QUERIES,
                'ai': bool(api_key(self.service)), 'api': bool(self.service.settings().get('niche_api_key'))}

    def options(self, data):
        """Checked choice of the user, ready to be saved with the job."""
        picked = {}
        for name, known, title in (('formats', FORMATS, 'формат'), ('themes', (ANY, *THEMES), 'тему'),
                                   ('languages', LANGUAGES, 'язык')):
            values = data.get(name)
            if not isinstance(values, list) or not values or any(
                    not isinstance(value, str) or value not in known for value in values):
                raise DomainError(f'Выберите {title} из списка.')
            picked[name] = list(dict.fromkeys(values))
        age = data.get('max_age', AGES[1])
        if type(age) is not int or age not in AGES:
            raise DomainError('Выберите возраст канала из списка.')
        if type(data.get('fresh', False)) is not bool:
            raise DomainError('Неверный параметр: fresh.')
        combos = self.combos(picked)
        if len(combos) > MAX_COMBOS:
            raise DomainError(f'Получилось сочетаний: {len(combos)}, а за раз можно до {MAX_COMBOS}. Уберите лишнее.')
        from ..material_search.ai_stock import api_key
        writer = api_key(self.service)
        if data.get('fresh') and writer:
            with self.db.transaction() as conn:
                for combo in combos:
                    conn.execute('DELETE FROM niche_seeds WHERE format=? AND theme=? AND language=?', combo)
        if not writer and len(self.seeds(combos)) < len(combos):
            raise DomainError('Запросы для подбора пишет DeepSeek: добавьте его ключ в настройках. '
                              'Без ключа ищите по своей теме.')
        return {'kind': 'find', **picked, 'max_age': age, 'young_days': age}

    @staticmethod
    def combos(options):
        return [(form, theme, code) for code in options['languages'] for form in options['formats']
                for theme in options['themes']]

    def seeds(self, combos):
        wanted = set(combos)
        rows = self.db.all('SELECT * FROM niche_seeds')
        return {key: json.loads(row['queries_json']) for row in rows
                if (key := (row['format'], row['theme'], row['language'])) in wanted}

    def _prepare(self, combos, topic, progress):
        """Queries of every combination; the missing ones are written once and kept."""
        ready = self.seeds(combos)
        missing = [combo for combo in combos if combo not in ready]
        if missing:
            from ..material_search.ai_stock import api_key, make_sdk
            progress(1, 'DeepSeek придумывает запросы')
            sdk = make_sdk(api_key(self.service)).with_options(timeout=60)
            try:
                fresh, cost = write_seeds(sdk, missing)
            except Exception as error:
                raise DomainError(f'Придумать запросы не удалось: {reason(error)}.') from None
            topic.cost += cost
            with self.db.transaction() as conn:
                for combo, lines in fresh.items():
                    conn.execute("""INSERT OR REPLACE INTO niche_seeds(format,theme,language,queries_json,created_at)
                                    VALUES(?,?,?,?,?)""", (*combo, dump(lines), now()))
            ready.update(fresh)
        if not ready:
            raise DomainError('DeepSeek не придумал подходящих запросов. Попробуйте ещё раз или выберите другую тему.')
        return ready

    def run(self, job, options, key, progress, check):
        """Channels of every language get into the catalogue as soon as they are ready: stopping loses nothing."""
        topic = Topic(None, None, check)
        combos = self.combos(options)
        seeds = self._prepare(combos, topic, progress)
        rules = Rules(max_age_days=options['max_age'], young_days=options['max_age'])
        api = YouTubeAPI(key) if key else None
        if api:
            try:
                api.check()
            except (RuntimeError, QuotaExceeded):
                api = None
                progress(2, 'API YouTube недоступен. Используются данные страниц каналов.')
        plan = {}       # language -> {query: title of the combination}
        for (form, theme, code), lines in seeds.items():
            for line in lines:
                plan.setdefault(code, {}).setdefault(line, title_of(form, theme))
        total, done, silent = sum(map(len, plan.values())), 0, 0
        seen, found = set(), []
        for index, (code, queries) in enumerate(plan.items()):
            language = LANGUAGES[code]
            low, high = 3 + 92 * index / len(plan), 3 + 92 * (index + 1) / len(plan)
            middle, channels = low + (high - low) * .6, {}
            for n, query in enumerate(queries):
                check()
                progress(int(low + (middle - low) * n / len(queries)), f'Ищу {language.where}: {query}', search=(done, total))
                done += 1
                try:
                    videos = self._videos(query, language)
                except SearchUnavailable:
                    silent += 1
                    progress(int(low), f'«{query}»: YouTube не ответил', search=(done, total))
                    if silent == done >= min(3, total):
                        raise       # no answer at all: there is nothing to wait for
                    continue
                for video in videos:
                    if video.channel_id not in seen:
                        channels.setdefault(video.channel_id, (video.channel, []))[1].append(query)
                progress(int(low + (middle - low) * (n + 1) / len(queries)),
                         f'«{query}»: роликов с просмотрами {len(videos)}', search=(done, total))
            seen.update(channels)
            loaded = self._load([Channel(id=i, name=name, language=code) for i, (name, _) in channels.items()],
                                api, rules, middle, high, progress, check)
            rows = self._finds(loaded, channels, language, rules, topic, progress, high)
            progress(int(high), f'{language.name[0].upper()}{language.name[1:]}: взлетевших каналов {len(rows)}')
            with self.db.transaction() as conn:
                self.catalog.remember(conn, rows, code, now(), job)
            found += rows
        if topic.cost:
            progress(97, f'ИИ за этот подбор: ${topic.cost:.4f} из ${MAX_COST_USD}')
        return [('Свежие растущие', found)]

    @staticmethod
    def _videos(query, language):
        """Long videos in the language that have views: only such a video can lead to a channel that took off."""
        def ask(period, popular):
            videos = [v for v in search(query, period, PER_QUERY, popular)
                      if v.duration >= MIN_MINUTES * 60 and v.views >= HIT_VIEWS]
            titles = restore_titles({v.id: v.title for v in videos}, language)
            titles = {v.id: titles.get(v.id, v.title) for v in videos}
            return [v for v in videos if language.owns(titles[v.id]) or language.possible(titles[v.id])]
        # Tried on 24.12.2026: a third of the channels of the last month had taken off, a sixth of those of the year.
        videos = ask('month', True)
        if len({v.channel_id for v in videos}) >= FEW_CHANNELS:
            return videos
        try:
            return list({v.id: v for v in (*videos, *ask('year', False))}.values())
        except SearchUnavailable:
            return videos

    @staticmethod
    def _load(channels, api, rules, low, high, progress, check):
        total, left = len(channels), list(channels)

        def tell():
            ready = total - len(left)
            progress(int(low + (high - low) * ready / max(total, 1)), f'Смотрю каналы: {ready} из {total}', channels=(ready, total))
        while api and left:
            check()
            try:
                api_enrich_all(api, left[:50], WORKERS, 4)
            except (RuntimeError, QuotaExceeded):
                break
            left = left[50:]
            tell()
        if left:
            executor = ThreadPoolExecutor(max_workers=WORKERS)
            try:
                # An open page has no dates of the videos, so an older channel cannot turn out to be a find.
                for n, _ in enumerate(as_completed([executor.submit(web_enrich, c, rules.young_days) for c in left]), 1):
                    check()
                    if n % WORKERS == 0 or n == len(left):
                        ready = total - len(left) + n
                        progress(int(low + (high - low) * ready / total), f'Смотрю каналы: {ready} из {total}', channels=(ready, total))
            finally:
                executor.shutdown(wait=True, cancel_futures=True)   # stopped: the channels in the queue are not asked for
        return [c for c in channels if not c.error]

    def _finds(self, loaded, origin, language, rules, topic, progress, place):
        finds = []
        for channel in loaded:
            if channel.age_days is not None and channel.age_days > rules.max_age_days or is_foreign(channel, language):
                continue
            if find_breakout(channel, rules, is_fresh(channel, rules)):
                finds.append(channel)
        scout = make_scout(self.service, language)
        if scout:
            scout.described = self.catalog.described()
        sellers = find_sellers(scout, topic, finds)
        rows = []
        for channel in finds:
            row = describe(channel, rules)
            rows.append({**row, 'Медиана посл. видео': channel.median_recent, 'Данные': channel.data_source,
                         'Продаёт товары': 'похоже, да' if channel.id in sellers else '',
                         '_Запросы': list(dict.fromkeys(origin[channel.id][1])), '_Язык': language.code})
        new = unlabelled(scout, rows)
        if new:
            progress(int(place), f'Описываю найденные каналы: {len(new)}')
            label_rows(scout, topic, new)
        return rows
