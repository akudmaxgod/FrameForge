"""Keys, the sign-in of one channel and its saved numbers."""
import html
import json
import os
import re
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from urllib.parse import parse_qs, urlsplit

from .. import settings_store
from ..db import dump, now
from ..domain import DomainError
from ..voice_routes import VoiceMedia
from . import adspower, google
from .plans import Plans

SIGN_IN_TIME = 15 * 60       # seconds the user has for the window of Google
MAX_MINE = 1000
LOOK_AGAIN = 10 * 60         # seconds between two looks at the new videos of a channel
STUDIO = 'https://studio.youtube.com/channel/'


class MyChannels:
    def __init__(self, service):
        self.db, self.lock, self.waiting, self.problems = service.db, Lock(), {}, {}
        self.plans, self.looked = Plans(service.db), {}
        self.seen = []        # profiles of the last list: a team has many, and the list comes slowly

    # Keys and tokens are encrypted for this Windows user and never sent to the page.
    def _keep(self, name, value):
        sealed = settings_store._seal(value)
        if os.name == 'nt' and not sealed.startswith(settings_store.MARK):
            raise DomainError('Windows не смог зашифровать ключ. Перезагрузите компьютер и повторите.')
        with self.db.transaction() as conn:
            conn.execute('INSERT OR REPLACE INTO my_channel_keys(name,value) VALUES(?,?)', (name, sealed))

    def _key(self, name):
        row = self.db.one('SELECT value FROM my_channel_keys WHERE name=?', (name,))
        return settings_store._open(row['value']) if row else ''

    def _need(self, name, message):
        value = self._key(name)
        if not value:
            raise DomainError(message)
        return value

    def _adspower(self):
        return self._need('adspower', 'Сначала сохраните ключ API AdsPower.')

    def _client(self):
        return json.loads(self._need('google', 'Сначала загрузите файл доступа Google.'))

    def save_adspower(self, data):
        key = data.get('key')
        if not isinstance(key, str) or not re.fullmatch(r'[\x21-\x7e]{8,500}', key.strip()):
            raise DomainError('Вставьте ключ API из настроек AdsPower.')
        found = self.seen = adspower.profiles(key.strip())          # a wrong key is not saved
        self._keep('adspower', key.strip())
        return {**self.show(), 'profiles': found}

    def save_google(self, data):
        client = {name: data.get(name) for name in ('client_id', 'client_secret')}
        if (not all(isinstance(value, str) and re.fullmatch(r'[\x21-\x7e]{8,300}', value) for value in client.values())
                or not client['client_id'].endswith('.apps.googleusercontent.com')):
            raise DomainError('Это не тот файл. Нужен JSON клиента с типом «Desktop app» из Google Cloud.')
        self._keep('google', json.dumps(client))
        return self.show()

    def profiles(self):
        self.seen = adspower.profiles(self._adspower())
        return {'profiles': self.seen}

    def _mine(self):
        return json.loads(self._key('mine') or '[]')

    def mark(self, data):
        """The AdsPower of a team shows everybody's profiles: the user marks those that may be visited from this computer."""
        chosen, mine = data.get('profiles'), data.get('mine')
        if (type(mine) is not bool or not isinstance(chosen, list) or not 1 <= len(chosen) <= MAX_MINE
                or not all(isinstance(item, str) and 0 < len(item) <= 100 for item in chosen)):
            raise DomainError('Выберите профили.')
        with self.lock:
            before = self._mine()
            after = list(dict.fromkeys([*before, *chosen])) if mine else [item for item in before if item not in chosen]
            if len(after) > MAX_MINE:
                raise DomainError(f'Отметить можно до {MAX_MINE} профилей.')
            self._keep('mine', json.dumps(after))
        return self.show()

    def show(self):
        rows = self.db.all('SELECT rowid AS place,channel_id,title,profile_json,state,message,info_json,updated_at FROM my_channels ORDER BY title')
        with self.lock:
            self._forget_old()
            waiting = [item['profile']['id'] for item in self.waiting.values()]
            problems = dict(self.problems)
        return {'adspower': bool(self._key('adspower')), 'google': bool(self._key('google')), 'mine': self._mine(), 'waiting': waiting, 'problems': problems, 'plans': self.plans.show(),
                'uploads': {row['channel_id']: json.loads(row['videos_json']) for row in self.db.all('SELECT channel_id,videos_json FROM my_channel_uploads')},
                'channels': [{'id': row['channel_id'], 'place': row['place'], 'title': row['title'], 'profile': json.loads(row['profile_json']),
                              'state': row['state'], 'message': row['message'], 'updated_at': row['updated_at'],
                              **self._with_reach(row['channel_id'], self._info(row['info_json']))} for row in rows]}

    def _with_reach(self, channel, info):
        """Impressions of covers and clicks on them, by day and by video. Days without a report have none."""
        numbers = info.get('numbers')
        if not numbers or not numbers['last']:
            return info
        rows = self.db.all('SELECT day,video_id,impressions,ctr FROM my_channel_reach WHERE channel_id=? AND day>=?', (channel, numbers['days'][0]['day']))
        # The documents call the rate a percentage and also «clicks divided by impressions»: a value over 1 settles it.
        part = .01 if any(row['ctr'] > 1 for row in rows) else 1
        days, videos = {}, {}
        for row in rows:
            clicks = row['impressions'] * row['ctr'] * part
            for place, key in ((days, row['day']), *(((videos, row['video_id']),) if row['day'] >= numbers['first'] else ())):
                shown, pressed = place.get(key, (0, 0))
                place[key] = shown + row['impressions'], pressed + clicks
        for item, (shown, pressed) in [(item, days[item['day']]) for item in numbers['days'] if item['day'] in days] + [
                (item, videos[item['video']]) for item in numbers['videos'] if item['video'] in videos]:
            item.update(impressions=shown, clicks=round(pressed, 2))
        return {**info, 'reach': 'ready' if rows else info.get('reach', '')}

    def _reach(self, channel, access):
        """The covers never spoil the main numbers: their failure is only told."""
        last = self.db.one('SELECT MAX(made) AS made FROM my_channel_reach WHERE channel_id=?', (channel,))['made']
        try:
            found = google.reach(access, last or '')
        except google.ApiOff:
            return 'off'
        except DomainError:
            return 'ready' if last else 'failed'
        with self.db.transaction() as conn:
            for day, made, rows in found:           # a later report of the same day is a corrected one
                conn.execute('DELETE FROM my_channel_reach WHERE channel_id=? AND day=?', (channel, day))
                conn.executemany('INSERT OR REPLACE INTO my_channel_reach(channel_id,day,video_id,impressions,ctr,made) VALUES(?,?,?,?,?,?)',
                                 [(channel, day, video, shown, rate, made) for video, shown, rate in rows or [('', 0, 0)]])
        return 'ready' if last or found else 'waiting'

    @staticmethod
    def _info(saved):
        info = json.loads(saved)
        days = (info.get('numbers') or {}).get('days')
        if days and not isinstance(days[0], dict):          # saved before the days became detailed
            info['numbers'] = None
        return info

    def _forget_old(self):
        for state in [state for state, item in self.waiting.items() if time.monotonic() - item['since'] > SIGN_IN_TIME]:
            del self.waiting[state]

    def _allowed(self, identity):
        """Channels of other countries are run from other addresses: an unmarked profile is never opened or asked about."""
        if identity not in self._mine():
            raise DomainError('Профиль не отмечен «Мой», поэтому Мираж в него не заходит.', 403)

    def _profile(self, identity):
        found = next((item for item in self.seen if item['id'] == identity), None)
        if not found:
            self.profiles()
            found = next((item for item in self.seen if item['id'] == identity), None)
            time.sleep(1.1)                             # AdsPower does not like two requests at once
        if not found:
            raise DomainError('Профиль не найден в AdsPower. Обновите список.', 404)
        return found

    def connect(self, data):
        """Opens the sign-in window of Google inside the chosen profile. The link is returned for the case it did not open."""
        client, port = self._client(), data.get('port')
        if type(port) is not int or not 0 < port < 65536:
            raise DomainError('Обновите страницу и повторите.')
        self._allowed(data.get('profile'))
        profile = self._profile(data.get('profile'))
        if profile['proxy']:            # the numbers are asked for from this computer, not through the proxy of the profile
            raise DomainError('У профиля свой прокси, а числа Мираж запрашивает с вашего IP. Такой канал здесь не подключается.')
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
        redirect = f'http://127.0.0.1:{port}/api/my-channels/signed-in'
        with self.lock:
            self._forget_old()
            for old in [key for key, item in self.waiting.items() if item['profile']['id'] == profile['id']]:
                del self.waiting[old]
            self.problems.pop(profile['id'], None)
            self.waiting[state] = {'profile': profile, 'verifier': verifier, 'redirect': redirect, 'since': time.monotonic()}
        url, problem = google.sign_in_url(client['client_id'], redirect, state, verifier), ''
        try:
            adspower.open_page(self._adspower(), profile['id'], url)
        except DomainError as error:
            problem = str(error)
        return {**self.show(), 'url': url, 'problem': problem}

    def cancel(self, data):
        with self.lock:
            for state in [key for key, item in self.waiting.items() if item['profile']['id'] == data.get('profile')]:
                del self.waiting[state]
        return self.show()

    def _finish(self, query):
        value = lambda name: (query.get(name) or [''])[0]
        with self.lock:
            self._forget_old()
            item = self.waiting.pop(value('state'), None)          # works once
        if not item:
            raise DomainError('Этот вход уже закончен или устарел. Нажмите «Подключить» ещё раз.')
        try:
            self._allowed(item['profile']['id'])
            if value('error') or not value('code'):
                raise DomainError('Вход отменён: Google не получил разрешения.')
            token, access = google.exchange(self._client(), value('code'), item['redirect'], item['verifier'])
            found = google.channel(access)
            self._keep('token:' + found['id'], token)
            with self.db.transaction() as conn:
                conn.execute("""INSERT INTO my_channels(channel_id,title,profile_json,state,message,info_json,updated_at)
                    VALUES(?,?,?,'ready','',?,NULL) ON CONFLICT(channel_id) DO UPDATE SET
                    title=excluded.title,profile_json=excluded.profile_json,state='ready',message=''""",
                             (found['id'], found['title'], dump(item['profile']), dump({'subscribers': found['subscribers'], 'numbers': None})))
        except DomainError as error:
            with self.lock:
                self.problems[item['profile']['id']] = str(error)
            raise
        self._collect(found['id'], access)
        return found['title']

    def signed_in(self, query):
        """The page Google returns to, inside the AdsPower profile."""
        try:
            title, text = 'Канал подключён', f'«{self._finish(query)}» уже в Мираже. Эту вкладку можно закрыть.'
        except DomainError as error:
            title, text = 'Канал не подключён', str(error)
        page = ('<!DOCTYPE html><html lang="ru"><meta charset="utf-8"><title>Мираж</title>'
                '<body style="background:#161617;color:#efeeea;font:17px/1.5 Segoe UI,sans-serif;max-width:560px;margin:15vh auto;padding:0 20px">'
                f'<h1 style="font-size:26px">{title}</h1><p>{html.escape(text)}</p></body></html>')
        # The address of this page holds a one-time code: it is not passed on to any other site.
        return VoiceMedia(page.encode(), 'text/html; charset=utf-8', {'Referrer-Policy': 'no-referrer'})

    def by_address(self, data):
        """A proxy of the profile may keep the page of Mirage from opening: the address of that page is enough."""
        address = data.get('address')
        parts = urlsplit(address.strip()) if isinstance(address, str) and len(address) < 5000 else None
        if not parts or parts.path != '/api/my-channels/signed-in':
            raise DomainError('Нужен адрес страницы, которая не открылась после входа. Он начинается с http://127.0.0.1')
        self._finish(parse_qs(parts.query))
        return self.show()

    def _collect(self, channel, access=None):
        """A failure keeps the previous numbers and is told next to them."""
        try:
            self._allowed(json.loads(self._row(channel)['profile_json'])['id'])
            access = access or google.refresh(self._client(), self._need('token:' + channel, 'Войдите в канал снова.'))
            found, state, message = google.channel(access), 'ready', ''
            if found['id'] != channel:
                raise DomainError('Google открыл другой канал. Войдите снова.')
            info = {'subscribers': found['subscribers'], 'numbers': google.numbers(access), 'reach': self._reach(channel, access)}
            self._look(channel, access)
        except DomainError as error:
            info, state, message = None, 'expired' if isinstance(error, google.SignInExpired) else 'error', str(error)
        with self.db.transaction() as conn:
            if info:
                conn.execute("UPDATE my_channels SET state='ready',message='',info_json=?,updated_at=? WHERE channel_id=?",
                             (dump(info), now(), channel))
            else:
                conn.execute('UPDATE my_channels SET state=?,message=? WHERE channel_id=?', (state, message, channel))

    def _look(self, channel, access):
        """New and waiting videos, for the plan. Without them the plan is marked by hand, so a failure is not shown."""
        self.looked[channel] = time.monotonic()
        try:
            videos = google.uploads(access)
        except google.SignInExpired:
            raise
        except (DomainError, KeyError, TypeError):
            return
        with self.db.transaction() as conn:
            conn.execute('INSERT OR REPLACE INTO my_channel_uploads(channel_id,videos_json,checked_at) VALUES(?,?,?)', (channel, dump(videos), now()))

    def look(self, data):
        """Asks YouTube about the channels that have a plan; the sign-in is not touched and no profile is opened."""
        late = time.monotonic() - LOOK_AGAIN
        ready = {row['channel_id']: json.loads(row['profile_json'])['id'] for row in self.db.all("SELECT channel_id,profile_json FROM my_channels WHERE state!='expired'")}
        due = {plan['channel'] for plan in self.plans.show() if plan['channel'] in ready and self.looked.get(plan['channel'], late) <= late}

        def one(channel):
            try:
                self._allowed(ready[channel])
                self._look(channel, google.refresh(self._client(), self._need('token:' + channel, 'Войдите в канал снова.')))
            except google.SignInExpired as error:
                with self.db.transaction() as conn:
                    conn.execute("UPDATE my_channels SET state='expired',message=? WHERE channel_id=?", (str(error), channel))
            except DomainError:
                self.looked[channel] = time.monotonic()
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(one, due))
        return self.show()

    def plan(self, action):
        def run(data):
            action(data)
            return self.show()
        return run

    def _row(self, channel):
        row = isinstance(channel, str) and self.db.one('SELECT channel_id,profile_json FROM my_channels WHERE channel_id=?', (channel,))
        if not row:
            raise DomainError('Канал не найден.', 404)
        return row

    def refresh(self, data):
        self._collect(self._row(data.get('channel'))['channel_id'])
        return self.show()

    def studio(self, data):
        row = self._row(data.get('channel'))
        profile = json.loads(row['profile_json'])['id']
        self._allowed(profile)
        adspower.open_page(self._adspower(), profile, STUDIO + row['channel_id'])
        return self.show()

    def remove(self, data):
        """Forgets the channel here and takes the permission back at Google when it answers."""
        row = self._row(data.get('channel'))
        channel = row['channel_id']
        token, taken_back = self._key('token:' + channel), True
        try:
            if token:
                self._allowed(json.loads(row['profile_json'])['id'])
                google.revoke(token)
        except DomainError:
            taken_back = False
        with self.db.transaction() as conn:
            conn.execute('DELETE FROM my_channels WHERE channel_id=?', (channel,))
            conn.execute('DELETE FROM my_channel_reach WHERE channel_id=?', (channel,))
            conn.execute('DELETE FROM my_channel_uploads WHERE channel_id=?', (channel,))
            conn.execute('DELETE FROM my_channel_keys WHERE name=?', ('token:' + channel,))
        self.plans.forget_channel(channel)
        return {**self.show(), 'taken_back': taken_back}


def dispatch(channels, method, path, data, query):
    tail = path.removeprefix('/api/my-channels').strip('/')
    if method == 'GET':
        if not tail:
            return channels.show()
        if tail == 'profiles':
            return channels.profiles()
        if tail == 'signed-in':
            return channels.signed_in(query)
    action = {'adspower': channels.save_adspower, 'google': channels.save_google, 'connect': channels.connect, 'mark': channels.mark, 'cancel': channels.cancel,
              'address': channels.by_address, 'refresh': channels.refresh, 'studio': channels.studio, 'remove': channels.remove, 'look': channels.look,
              'plan': channels.plan(channels.plans.save), 'plan-mark': channels.plan(channels.plans.mark), 'plan-drop': channels.plan(channels.plans.drop)}.get(tail)
    if method == 'POST' and action:
        return action(data if isinstance(data, dict) else {})
    raise DomainError('Не найдено.', 404)
