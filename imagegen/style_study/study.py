"""The study of one channel: frames of three videos -> answers of Google -> techniques the user keeps or drops."""
import json
import re
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from typing import Dict

from pydantic import BaseModel

from ..db import dump, now
from ..domain import DomainError
from ..niche_finder.catalog import cover_id
from ..niche_finder.formats import day_is_over, google_reason
from ..niche_finder.watch import CHANNEL_ID, page_of
from . import count, frames, moves, pilot, profile, review, story
from .abilities import BASE, ability
from .look import look

MAX_VIDEOS = 3
MAX_COST_USD = .06
SHEET = 9
BUSY_WAIT = 60         # seconds
ALIKE = 80             # per cent: below it the user is told that the study is not exact

MERGE_SYSTEM = (
    'На входе names — названия того, что видно в кадрах роликов, и known — словарь. Одно и то же бывает названо '
    'по-разному. Верни JSON {"same":{"название из names":"общее название"}} только для тех, кого надо объединить: '
    'если смысл совпадает со словом из known, бери его, иначе самое понятное из names. Разное не объединяй.'
)


class _Merge(BaseModel):
    same: Dict[str, str]


class Studies:
    def __init__(self, service, cover=None):
        """cover(video_id) -> JPEG bytes of its cover."""
        self.service, self.db, self.cover, self.reviewing = service, service.db, cover, Lock()
        self.root = service.root / 'niches' / 'style'

    def _row(self, channel):
        if not isinstance(channel, str) or not CHANNEL_ID.fullmatch(channel):
            raise DomainError('Канал не найден.', 404)
        row = (self.db.one('SELECT row_json FROM niche_watch WHERE channel_id=?', (channel,))
               or self.db.one('SELECT row_json FROM niche_channels WHERE channel_id=?', (channel,)))
        if not row:
            raise DomainError('Канал не найден. Нажмите у него «Следить» ещё раз.', 404)
        return json.loads(row['row_json'])

    def _saved(self, channel):
        row = self.db.one('SELECT study_json,made_at FROM style_studies WHERE channel_id=?', (channel,))
        if not row:
            return None
        study = json.loads(row['study_json'])
        if 'techniques' not in study:       # the study was deleted, only the link to its profile is left
            return None
        for item in study['techniques']:        # Mirage learns new things after the study was made
            item.update(ability(item['kind'], item['name']))
        return {**study, 'made_at': row['made_at']}

    def _link(self, channel):
        row = self.db.one('SELECT study_json FROM style_studies WHERE channel_id=?', (channel,))
        return row and json.loads(row['study_json']).get('profile_id')

    def _key(self):
        return (self.service.settings().get('google_api_key') or '').strip()

    def show(self, channel):
        row, study = self._row(channel), self._saved(channel)
        offered = [hit.get('Ссылка на видео') for hit in row.get('_Хиты') or () if cover_id({'_Хиты': [hit]})][:MAX_VIDEOS]
        return {'channel': channel, 'name': row.get('Канал') or '', 'offered': offered, 'ai': bool(self._key()),
                'limit': MAX_COST_USD, 'study': study, 'language': row.get('_Язык') or 'ru',
                'profile': self._profile(self._link(channel))}

    def options(self, data):
        row, links = self._row(data.get('channel')), data.get('videos')
        if not isinstance(links, list) or not 1 <= len(links) <= MAX_VIDEOS or any(
                not isinstance(text, str) or len(text) > 300 for text in links):
            raise DomainError(f'Нужны ссылки на ролики: от 1 до {MAX_VIDEOS}.')
        videos = []
        for text in links:
            try:
                page = page_of(text) or ''
            except ValueError:
                page = ''
            found = re.fullmatch(r'https://www\.youtube\.com/watch\?v=([A-Za-z0-9_-]{11})', page)
            if not found:
                raise DomainError('Одна из ссылок не ведёт на ролик YouTube.')
            videos.append(found.group(1))
        if not self._key():
            raise DomainError('Кадры смотрит Google: добавьте его ключ в настройках.')
        return {'kind': 'style', 'channel': data['channel'], 'videos': list(dict.fromkeys(videos))}, row.get('Канал') or ''

    def run(self, job, options, key, progress, check):
        spent, videos, told, second, lost, total = [0.], [], [], None, [], len(options['videos'])
        for index, video in enumerate(options['videos']):
            low = 2 + 70 * index / total
            progress(int(low), f'Ролик {index + 1} из {total}: беру кадры', videos=(index, total))
            try:
                info = frames.load(video, self.root / options['channel'], check)
            except Exception:       # yt-dlp raises its own types; the text may hold a signed address
                progress(int(low), f'Ролик {index + 1}: YouTube не отдал кадры, пропускаю')
                continue
            images = frames.pictures(self.root / options['channel'], video, len(info['times']))
            scenes = frames.scenes(images)
            chosen = [scene[len(scene) // 2] for scene in scenes]
            parts = [chosen[n:n + SHEET] for n in range(0, len(chosen), SHEET)]
            answers = [None] * len(images)
            for n in range(0, len(parts), 3):
                check()
                progress(int(low + 70 / total * (.1 + .9 * n / len(parts))), f'Ролик {index + 1} из {total}: Google смотрит кадры, лист {n + 1} из {len(parts)}')
                group = parts[n:n + 3]
                if not videos and not n:        # one sheet is asked about twice: is the answer worth trusting?
                    group = [*group, group[0]]
                seen = self._look([[images[i] for i in part] for part in group], spent, lost, lambda text: progress(int(low), text), check)
                if not videos and not n:
                    second = (seen[0], seen.pop())
                for part, answer in zip(group, seen):
                    for place, item in answer.items():
                        answers[part[place]] = item
            for scene, number in zip(scenes, chosen):
                for frame in scene:
                    answers[frame] = answers[number]
            told.append({key: info.get(key) for key in ('duration', 'speech', 'parts')})
            info = {key: value for key, value in info.items() if key not in ('speech', 'parts')}      # other people's words are not kept
            videos.append({**info, 'frames': answers, 'scenes': len(scenes),
                           'palette': frames.palette([images[i] for i in chosen])})
            progress(int(low + 70 / total), f'Ролик {index + 1} разобран: разных картинок {len(scenes)}', videos=(index + 1, total))
        if not videos:
            raise DomainError('YouTube не отдал кадры ни одного ролика. Попробуйте другие ролики или повторите позже.')
        progress(74, 'Свожу приёмы вместе')
        self._merge(videos, spent)
        found = count.techniques(videos)
        if not found:
            raise DomainError('Google не смог назвать приёмы в этих кадрах. Попробуйте другие ролики.')
        deep = self._deep(options['channel'], videos, told, spent, progress, check)
        found += deep.pop('techniques')
        if lost:
            deep['gaps'].insert(0, f'часть кадров, листов: {len(lost)} ({lost[-1]})')
        previous = self._saved(options['channel']) or {}
        deep['reviews'] = self._reviews(options['channel'], videos, told, previous.get('reviews') or {}, spent, deep['gaps'], progress, check)
        # What the user has decided before is kept when the channel is studied again.
        old = {(item['kind'], item['name']): item['take'] for item in previous.get('techniques', [])}
        for item in found:
            item['take'] = old.get((item['kind'], item['name']), item['take'])
        known = sum(bool(f) for v in videos for f in v['frames'])
        study = {'videos': videos, 'techniques': found, 'pace': count.pace(videos), 'sizes': count.usual(videos, 'size'),
                 'backgrounds': count.usual(videos, 'background'), 'ai_share': count.ai_share(videos), 'agreement': count.agreement(*second),
                 'known': round(100 * known / sum(len(v['frames']) for v in videos)), 'cost': round(spent[0], 4), **deep, 'profile_id': self._link(options['channel'])}
        with self.db.transaction() as conn:
            conn.execute('INSERT OR REPLACE INTO style_studies(channel_id,study_json,made_at) VALUES(?,?,?)',
                         (options['channel'], dump(study), now()))
        progress(98, f'ИИ за этот разбор: ${spent[0]:.4f} из ${MAX_COST_USD}')
        return []

    def _deep(self, channel, videos, told, spent, progress, check):
        """Joins, movement, manner of drawing and the way of telling. Every part may fail: the quick study stays."""
        key, model = self._key(), self.service.settings().get('google_text_model') or 'gemini-3.1-flash-lite'
        video, result, shots, titles, seconds, gaps = videos[0], {'techniques': []}, [], '', 0, []
        progress(76, 'Google описывает манеру рисунка')
        try:
            images = frames.pictures(self.root / channel, video['id'], len(video['times']))
            step = max(1, len(images) // SHEET)
            sheet = frames.sheet(images[step // 2::step][:SHEET])
            try:
                result['manner'], cost = moves.manner(key, model, sheet)
            except Exception as error:
                if not self._busy(error):
                    raise
                self._wait(lambda text: progress(76, text), check)
                result['manner'], cost = moves.manner(key, model, sheet)
            spent[0] += cost
        except Exception as error:
            gaps.append(f'манера рисунка ({google_reason(error)})')
        starts = moves.pieces(video['duration'], told[0].get('parts') or [])
        for n, start in enumerate(starts):
            check()
            if spent[0] + moves.PIECE_COST > MAX_COST_USD:
                gaps.append('часть переходов: кончился предел денег')
                break
            progress(78 + 5 * n, f'Google смотрит переходы и движение, отрезок {n + 1} из {len(starts)}')
            end = min(start + moves.PIECE, int(video['duration']))
            for attempt in range(2):
                try:
                    (found, words, cost), problem = moves.watch(key, model, video['id'], start, end), None
                    break
                except Exception as error:
                    problem = error
                if attempt or not self._busy(problem):
                    break
                self._wait(lambda text: progress(78 + 5 * n, text), check)
            if problem:
                gaps.append(f'переходы и движение ({google_reason(problem)})')
                break
            shots, titles, seconds, spent[0] = shots + found, titles or words, seconds + end - start, spent[0] + cost
        if shots:
            result['techniques'], result['exact_pace'] = moves.techniques(video, shots, seconds)
            result['titles'] = titles
        check()
        progress(94, 'Смотрю, как построен рассказ')
        speeds = [speed for item in told if (speed := story.words_per_minute(item.get('speech') or [], item['duration']))]
        result['words_per_minute'] = round(sum(speeds) / len(speeds)) if speeds else None
        try:
            result['story'], cost = story.structure(self.service, told)
            spent[0] += cost
        except Exception:
            result['story'] = None
        if not result['story']:
            gaps.append('строение рассказа (YouTube не отдал субтитры и главы, или нет ключа DeepSeek)')
        return {**result, 'gaps': gaps}

    def _reviews(self, channel, videos, told, ready, spent, gaps, progress, check):
        """{video: review}. A video reviewed before is not paid for again and keeps what the user has chosen."""
        result, median = {}, self._row(channel).get('Медиана посл. видео')
        for n, (video, info) in enumerate(zip(videos, told)):
            check()
            if video['id'] in ready:
                result[video['id']] = ready[video['id']]
                continue
            progress(95 + n, f'Ролик {n + 1}: ищу сильные и слабые стороны')
            if spent[0] + review.COST > MAX_COST_USD:
                gaps.append('сильные и слабые стороны части роликов: кончился предел денег')
                break
            try:
                result[video['id']], cost = review.make(self.service, video['id'], info.get('speech'), median, self.cover)
                spent[0] += cost
            except Exception as error:
                gaps.append('сильные и слабые стороны' + (f' ({str(error).rstrip(".")})' if isinstance(error, DomainError) else ''))
                break
        return result

    def review(self, data):
        """The same for one video of a ready study, without studying its frames again."""
        channel, video = data.get('channel'), data.get('video')
        if not any(item['id'] == video for item in self._study(channel)['videos']):
            raise DomainError('Ролик не найден.', 404)
        if not self.reviewing.acquire(blocking=False):
            raise DomainError('Один ролик уже оценивается. Подождите минуту.', 409)
        try:
            made, cost = review.make(self.service, video, self._told(channel, video).get('speech'), self._row(channel).get('Медиана посл. видео'), self.cover)
            study = self._study(channel)            # the user may have changed the choice meanwhile
            study.setdefault('reviews', {})[video] = made
            study['cost'] = round(study['cost'] + cost, 4)
            self._store(channel, study)
        finally:
            self.reviewing.release()
        return self.show(channel)

    def _told(self, channel, video):
        path = self.root / channel / video / 'video.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}

    def _look(self, sheets, spent, lost, say, check):
        """Answers for the sheets. A sheet Google has not answered stays unknown; the study stops when none is answered."""
        if spent[0] >= MAX_COST_USD:
            raise DomainError(f'Кончился предел ${MAX_COST_USD} за разбор. Возьмите один-два ролика вместо трёх.')
        key, model = self._key(), self.service.settings().get('google_text_model') or 'gemini-3.1-flash-lite'

        def ask(images):
            try:
                return *look(key, model, frames.sheet(images), len(images)), None
            except ValueError:          # twice a broken answer: these frames stay unknown and are not counted
                return {}, 0., None
            except Exception as error:
                return {}, 0., error
        with ThreadPoolExecutor(max_workers=4) as executor:
            replies = list(executor.map(ask, sheets))
            busy = [n for n, (*_, error) in enumerate(replies) if self._busy(error)]
            if busy:
                self._wait(say, check)
                for n, reply in zip(busy, executor.map(ask, [sheets[n] for n in busy])):
                    replies[n] = reply
        spent[0] += sum(cost for _, cost, _ in replies)
        errors = [error for *_, error in replies if error]
        refused = next((error for error in errors if getattr(error, 'code', None) in (400, 401, 403, 404)), None)
        if refused or len(errors) == len(sheets) > 1:      # a single last sheet is not worth the whole study
            raise DomainError(f'Разбор остановился: {google_reason(refused or errors[0])}.')
        lost += map(google_reason, errors)
        return [answer for answer, *_ in replies]

    @staticmethod
    def _busy(error):
        return getattr(error, 'code', None) == 429 and not day_is_over(error)

    @staticmethod
    def _wait(say, check):
        say('Google просит подождать минуту, потом продолжу')     # its limit is per minute
        for _ in range(BUSY_WAIT):
            check()
            time.sleep(1)

    def _merge(self, videos, spent):
        """«План города» and «карта сверху» are one technique. Without DeepSeek the names stay as they are."""
        from ..material_search.ai_stock import api_key, ask_json, make_sdk
        names = {f['base'] for v in videos for f in v['frames'] if f} - set(BASE) - {count.EMPTY}
        key = api_key(self.service)
        if not names or not key:
            return
        try:
            reply, usage = ask_json(make_sdk(key).with_options(timeout=40), MERGE_SYSTEM,
                                    {'names': sorted(names), 'known': list(BASE)}, _Merge, max_tokens=1000)
        except Exception:       # an optional step: nothing is lost without it
            return
        spent[0] += usage['cost_usd']
        same = {old: new for old, new in reply.same.items() if old in names and (new in BASE or new in names)}
        for video in videos:
            video['frames'] = [f and {**f, 'base': same.get(f['base'], f['base'])} for f in video['frames']]

    def keep(self, data):
        study = self._saved(data.get('channel')) if self._row(data.get('channel')) else None
        item = next((t for t in (study or {}).get('techniques', []) if t['kind'] == data.get('kind') and t['name'] == data.get('name')), None)
        if study and data.get('kind') in ('strong', 'weak'):        # advice of a review: name is «video:number»
            video, _, number = str(data.get('name')).rpartition(':')
            side = ((study.get('reviews') or {}).get(video) or {}).get(data['kind']) or []
            item = side[int(number)] if re.fullmatch(r'\d', number) and int(number) < len(side) else None
        if not item or type(data.get('take')) is not bool:
            raise DomainError('Приём не найден.', 404)
        item['take'] = data['take']
        study.pop('made_at')
        with self.db.transaction() as conn:
            conn.execute('UPDATE style_studies SET study_json=? WHERE channel_id=?', (dump(study), data['channel']))
        return self.show(data['channel'])

    def _study(self, channel):
        self._row(channel)
        study = self._saved(channel)
        if not study:
            raise DomainError('Сначала сделайте разбор канала.', 404)
        return study

    def _store(self, channel, study):
        study = {key: value for key, value in study.items() if key != 'made_at'}
        with self.db.transaction() as conn:
            conn.execute('UPDATE style_studies SET study_json=? WHERE channel_id=?', (dump(study), channel))

    def profile(self, data):
        channel, name = data.get('channel'), data.get('name')
        study = self._study(channel)
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
            raise DomainError('Назовите профиль: до 100 символов.')
        study['profile_id'] = profile.save(self.service, study, name.strip())['id']
        self._store(channel, study)
        return self.show(channel)

    def _with_profile(self, channel):
        study = self._study(channel)
        made = study.get('profile_id') and self._profile(study['profile_id'])
        if not made:
            raise DomainError('Сначала сделайте профиль из отмеченных приёмов.')
        return {**study, 'profile_rules': made['story_rules']}

    def _profile(self, identity):
        row = self.db.one('SELECT id FROM channel_profiles WHERE id=? AND is_archived=0', (identity,))
        made = row and self.service.get_channel(identity)
        return made and {'id': identity, 'name': made['name'], 'version': made['active_version']['version_number'],
                         **{key: made['active_version'][key] for key in ('style_prompt', 'line_style', 'background_style', 'color_palette',
                                                                         'composition_rules', 'animation_rules', 'story_rules')}}

    def topics(self, data):
        return pilot.topics(self.service, self._with_profile(data.get('channel')), self._row(data['channel']), data)

    def script(self, data):
        return pilot.script(self.service, self._with_profile(data.get('channel')), data)

    def compare(self, channel):
        return pilot.compare(self.service, self._study(channel))

    def forget_profile(self, data):
        """The profile leaves the lists. Projects made from it keep their version."""
        channel = data.get('channel')
        self._row(channel)
        if not self._profile(identity := self._link(channel)):
            raise DomainError('Профиль уже удалён.', 404)
        self.service.archive_channel(identity)
        return self.show(channel)

    def remove(self, data):
        channel = data.get('channel')
        self._row(channel)
        profile_id = self._link(channel)
        with self.db.transaction() as conn:
            if self._profile(profile_id):       # a later study of the channel continues the same profile
                conn.execute('UPDATE style_studies SET study_json=? WHERE channel_id=?', (dump({'profile_id': profile_id}), channel))
            else:
                conn.execute('DELETE FROM style_studies WHERE channel_id=?', (channel,))
        shutil.rmtree(self.root / channel, ignore_errors=True)
        return self.show(channel)

    def text(self, channel, video):
        """What is said in a studied video, for the user to read and copy. It never goes into the study or a profile."""
        found = next((item for item in self._study(channel)['videos'] if item['id'] == video), None)
        if not found:
            raise DomainError('Ролик не найден.', 404)
        path, info = self.root / channel / video / 'video.json', self._told(channel, video)
        if not info.get('speech'):      # YouTube often refuses the captions and gives them a minute later
            try:
                info['speech'] = story.speech(frames.describe_video(video)[0])
            except Exception:           # yt-dlp raises its own types; the text may hold a signed address
                raise DomainError('YouTube сейчас не отдал субтитры. Попробуйте через минуту.', 502) from None
            if info['speech'] and path.is_file():
                path.write_text(json.dumps(info, ensure_ascii=False), encoding='utf-8')
        text = story.plain_text(info['speech'], info.get('parts') or ())
        if not text:
            raise DomainError('У этого ролика нет субтитров, поэтому текст взять неоткуда.')
        return {'text': text, 'words': len(text.split())}

    def frame(self, channel, video, number):
        if not CHANNEL_ID.fullmatch(channel) or not frames.VIDEO_ID.fullmatch(video) or not re.fullmatch(r'\d{1,3}', number):
            raise DomainError('Кадр не найден.', 404)
        path = self.root / channel / video / f'{int(number)}.jpg'
        if not path.is_file():
            raise DomainError('Кадр не найден.', 404)
        return path.read_bytes()
