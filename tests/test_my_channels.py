"""Own channels: AdsPower opens a profile, Google gives read-only numbers. No real program or site is asked."""
import io
import json
import time
import unittest
from datetime import date, datetime
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, unquote, urlsplit

from imagegen.domain import DomainError
from imagegen.my_channels import adspower, channels, google, plans
from imagegen.server import Application

KEY, CLIENT = 'ads-secret-key', {'client_id': '1-a.apps.googleusercontent.com', 'client_secret': 'google-client-secret'}
PROFILE = {'profile_id': 'p1', 'profile_no': '10', 'name': 'DE', 'group_name': 'Группа А', 'username': 'owner@example.com', 'password': 'hidden-password',
           'ip_country': 'de',
           'user_proxy_config': {'proxy_soft': 'no_proxy', 'proxy_password': 'hidden-proxy'}}


class MyChannelsTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.app = Application(folder.name)
        self.mine, self.opened, self.refusals, self.asked, self.proxy = self.app.my_channels, [], {}, 0, 'no_proxy'
        self.scope = ' '.join(google.SCOPES)
        self.uploads = []
        self.ordered, self.reports, self.csv = False, [], {}
        for item in (patch.object(adspower, '_send', self.local), patch.object(google, 'urlopen', self.web), patch.object(channels.time, 'sleep')):
            item.start()
            self.addCleanup(item.stop)

    def local(self, url, method='GET', body=None, key='', timeout=20):
        if '/json/new' in url:
            self.opened.append(unquote(url.split('?', 1)[1]))
            return {}
        if key != KEY:
            return {'code': -1, 'msg': 'Require api-key'}
        if url.endswith('/list'):
            return {'code': 0, 'data': {'list': [{**PROFILE, 'user_proxy_config': {'proxy_soft': self.proxy}}] if body['page'] == 1 else []}}
        return {'code': 0, 'data': {'debug_port': '9333'}}

    def web(self, request, timeout):
        self.asked += 1
        parts = urlsplit(request.full_url)
        if error := self.refusals.get(parts.path):
            raise error
        query = parse_qs(parts.query)
        if parts.path == '/token':
            sent = parse_qs(request.data.decode())
            self.assertEqual(sent['client_secret'], [CLIENT['client_secret']])
            reply = {'access_token': 'access-secret', 'refresh_token': 'refresh-secret', 'scope': self.scope}
        elif parts.path == '/revoke':
            reply = {}
        elif parts.path == '/v1/jobs':
            if request.data:
                self.assertEqual(json.loads(request.data)['reportTypeId'], 'channel_reach_basic_a1')
                self.ordered = True
            reply = {'jobs': [{'id': 'other', 'reportTypeId': 'x'}, {'id': 'j1', 'reportTypeId': 'channel_reach_basic_a1'}] if self.ordered else []}
        elif parts.path == '/v1/jobs/j1/reports':
            reply = {'reports': [item for item in self.reports if item['createTime'] > query.get('createdAfter', [''])[0]]}
        elif parts.path.startswith('/v1/media/'):
            self.assertEqual(request.get_header('Authorization'), 'Bearer access-secret')
            return io.BytesIO(('date,channel_id,video_id,video_thumbnail_impressions,video_thumbnail_impressions_ctr\n' + self.csv[parts.path[-1]]).encode())
        elif parts.path.endswith('/playlistItems'):
            self.assertEqual(query['playlistId'], ['UU1'])
            reply = {'items': [{'contentDetails': {'videoId': item['id']}} for item in self.uploads]}
        elif parts.path.endswith('/videos') and 'status' in query['part'][0]:
            reply = {'items': self.uploads}
        elif parts.path.endswith('/channels'):
            reply = {'items': [{'id': 'UC1', 'contentDetails': {'relatedPlaylists': {'uploads': 'UU1'}}, 'snippet': {'title': 'Космос <b>'}, 'statistics': {'subscriberCount': '112'}}]}
        elif parts.path.endswith('/videos'):
            reply = {'items': [{'id': 'v1', 'snippet': {'title': 'Марс'}}]}
        elif query.get('dimensions') == ['day']:
            reply = {'columnHeaders': [{'name': n} for n in ('day', *google.DAILY.split(','))],
                     'rows': [[day, views, views * 2, 40, 1, 0] for day, views in (('2026-11-20', 3), ('2026-12-20', 5), ('2026-12-22', 7), ('2026-12-23', 0), ('2026-12-24', 0))]}
        elif query.get('dimensions') == ['video']:
            reply = {'columnHeaders': [{'name': n} for n in ('video', 'views', 'averageViewDuration', 'averageViewPercentage')],
                     'rows': [['v1', 9, 60, 40.5], ['v2', 3, 30, 20]]}
        else:
            self.assertEqual((query['startDate'], query['endDate']), (['2026-11-25'], ['2026-12-22']))
            reply = {'columnHeaders': [{'name': n} for n in ('views', 'averageViewDuration', 'averageViewPercentage', 'subscribersGained', 'subscribersLost')],
                     'rows': [[12, 55, 38.1, 4, 1]]}
        return io.BytesIO(json.dumps(reply).encode())

    def call(self, method, tail='', data=None, query=None):
        return self.app.dispatch(method, '/api/my-channels' + tail, data or {}, query_params=query)

    def ready(self):
        self.call('POST', '/adspower', {'key': KEY})
        self.call('POST', '/google', CLIENT)
        self.call('POST', '/mark', {'profiles': ['p1'], 'mine': True})

    def sign_in(self):
        started = self.call('POST', '/connect', {'profile': 'p1', 'port': 8765})
        self.assertEqual(started['waiting'], ['p1'])
        self.assertEqual(self.opened[-1], started['url'])
        asked = parse_qs(urlsplit(started['url']).query)
        return {'state': asked['state'], 'code': ['one-time-code']}, asked

    def test_the_whole_way_of_one_channel(self):
        self.ready()
        answer, asked = self.sign_in()
        self.assertEqual(asked['redirect_uri'], ['http://127.0.0.1:8765/api/my-channels/signed-in'])
        self.assertTrue(all('readonly' in scope for scope in asked['scope'][0].split()))
        page = self.call('GET', '/signed-in', query=answer)
        self.assertIn('Космос &lt;b&gt;', page.data.decode())
        shown = self.call('GET')
        entry = shown['channels'][0]
        self.assertEqual((shown['waiting'], entry['state'], entry['subscribers'], entry['profile']['number']), ([], 'ready', 112, '10'))
        numbers = entry['numbers']
        self.assertEqual((numbers['first'], numbers['last'], len(numbers['days'])), ('2026-11-25', '2026-12-22', 56))    # days not counted yet are left out
        self.assertEqual(([(d['day'], d['views'], d['estimatedMinutesWatched']) for d in numbers['days'][-2:]], numbers['totals']['views']), ([('2026-12-21', 0, 0), ('2026-12-22', 7, 14)], 12))
        self.assertEqual(sum(d['views'] for d in numbers['days'][:28]), 3)                    # the period before, to compare with
        self.assertEqual([video['title'] for video in numbers['videos']], ['Марс', 'Ролик удалён или закрыт'])
        self.call('POST', '/studio', {'channel': 'UC1'})
        self.assertEqual(self.opened[-1], 'https://studio.youtube.com/channel/UC1')
        self.assertIn('устарел', self.call('GET', '/signed-in', query=answer).data.decode())       # the state works once
        left = self.call('POST', '/remove', {'channel': 'UC1'})
        self.assertEqual((left['channels'], left['taken_back']), ([], True))
        self.assertIsNone(self.mine.db.one("SELECT name FROM my_channel_keys WHERE name LIKE 'token:%'"))

    def test_nothing_secret_is_shown_or_kept_open(self):
        self.ready()
        self.call('GET', '/signed-in', query=self.sign_in()[0])
        answers = json.dumps([self.call('GET'), self.call('GET', '/profiles')], ensure_ascii=False)
        stored = json.dumps([dict(row) for table in ('my_channels', 'my_channel_keys') for row in self.mine.db.all('SELECT * FROM ' + table)])
        for secret in (KEY, CLIENT['client_secret'], 'refresh-secret', 'access-secret', 'hidden', 'owner@example.com'):
            self.assertNotIn(secret, answers)
            self.assertNotIn(secret, stored)
        self.assertEqual(self.call('GET', '/profiles')['profiles'], [{'id': 'p1', 'number': '10', 'name': 'DE', 'group': 'Группа А', 'country': 'DE', 'proxy': False}])

    def test_a_failure_keeps_the_previous_numbers(self):
        self.ready()
        self.call('GET', '/signed-in', query=self.sign_in()[0])
        for path, error, state, words in (
                ('/token', HTTPError('u', 400, 'x', {}, io.BytesIO(b'{"error":"invalid_grant","error_description":"secret"}')), 'expired', 'Вход в Google истёк'),
                ('/v2/reports', HTTPError('u', 403, 'x', {}, io.BytesIO(b'{"error":{"errors":[{"reason":"accessNotConfigured"}]}}')), 'error', 'YouTube Analytics API'),
                ('/v2/reports', URLError('secret'), 'error', 'не ответил')):
            with self.subTest(words):
                self.refusals = {path: error}
                entry = self.call('POST', '/refresh', {'channel': 'UC1'})['channels'][0]
                self.assertEqual((entry['state'], entry['numbers']['totals']['views']), (state, 12))
                self.assertIn(words, entry['message'])
                self.assertNotIn('secret', entry['message'])
        self.refusals = {}
        self.assertEqual(self.call('POST', '/refresh', {'channel': 'UC1'})['channels'][0]['message'], '')

    def test_sign_in_by_the_address_and_its_refusals(self):
        self.ready()
        answer = self.sign_in()[0]
        with self.assertRaises(DomainError):
            self.call('POST', '/address', {'address': 'https://example.com/?code=1'})
        address = f'http://127.0.0.1:8765/api/my-channels/signed-in?state={answer["state"][0]}&code=c'
        self.assertEqual(len(self.call('POST', '/address', {'address': address})['channels']), 1)
        self.scope = google.SCOPES[0]                                   # the user has left one permission out
        self.assertIn('Не хватает разрешений', self.call('GET', '/signed-in', query=self.sign_in()[0]).data.decode())
        self.assertIn('Не хватает разрешений', self.call('GET')['problems']['p1'])
        late = self.sign_in()[0]
        with patch.object(channels.time, 'monotonic', return_value=time.monotonic() + channels.SIGN_IN_TIME + 1):
            self.assertIn('устарел', self.call('GET', '/signed-in', query=late).data.decode())

    def test_own_profiles_of_a_team_are_remembered(self):
        self.ready()
        self.call('POST', '/mark', {'profiles': ['p1'], 'mine': False})
        self.assertEqual(self.call('GET')['mine'], [])
        self.assertEqual(self.call('POST', '/mark', {'profiles': ['p1', 'p2', 'p1'], 'mine': True})['mine'], ['p1', 'p2'])
        self.assertEqual(channels.MyChannels(self.app.service).show()['mine'], ['p1', 'p2'])       # also after a restart
        self.assertEqual(self.call('POST', '/mark', {'profiles': ['p1', 'p2'], 'mine': False})['mine'], [])
        for wrong in ({}, {'profiles': [], 'mine': True}, {'profiles': ['p1'], 'mine': 'yes'}, {'profiles': [5], 'mine': True}):
            with self.assertRaises(DomainError):
                self.call('POST', '/mark', wrong)

    def test_an_unmarked_profile_is_never_visited(self):
        self.ready()
        self.call('GET', '/signed-in', query=self.sign_in()[0])
        waiting = self.sign_in()[0]                                     # a second sign-in is under way when the mark is taken off
        self.call('POST', '/mark', {'profiles': ['p1'], 'mine': False})
        opened, asked = len(self.opened), self.asked
        for path, data in (('/connect', {'profile': 'p1', 'port': 8765}), ('/studio', {'channel': 'UC1'})):
            with self.assertRaisesRegex(DomainError, 'не заходит'):
                self.call('POST', path, data)
        self.assertIn('не заходит', self.call('GET', '/signed-in', query=waiting).data.decode())
        kept = self.call('POST', '/refresh', {'channel': 'UC1'})['channels'][0]
        self.assertIn('не заходит', kept['message'])
        self.assertEqual(kept['numbers']['totals']['views'], 12)
        self.assertFalse(self.call('POST', '/remove', {'channel': 'UC1'})['taken_back'])
        self.assertEqual((len(self.opened), self.asked), (opened, asked))       # nothing opened, nothing sent
        self.call('POST', '/mark', {'profiles': ['p1'], 'mine': True})
        self.proxy = 'other'
        self.call('GET', '/profiles')
        with self.assertRaisesRegex(DomainError, 'свой прокси'):
            self.call('POST', '/connect', {'profile': 'p1', 'port': 8765})
        self.assertEqual((len(self.opened), self.asked), (opened, asked))

    def report(self, name, day, made, rows, host='youtubereporting.googleapis.com'):
        self.csv[name] = rows
        self.reports.append({'startTime': day + 'T08:00:00Z', 'createTime': made, 'downloadUrl': f'https://{host}/v1/media/{name}'})

    def test_covers_are_ordered_once_and_come_later(self):
        self.ready()
        self.call('GET', '/signed-in', query=self.sign_in()[0])
        entry = lambda: self.call('POST', '/refresh', {'channel': 'UC1'})['channels'][0]
        self.assertTrue(self.ordered)
        self.assertEqual(self.call('GET')['channels'][0]['reach'], 'waiting')
        self.report('a', '2026-12-20', '2026-12-26T01:00:00Z', '20261220,UC1,v1,1000,0.05\n20261220,UC1,,7,0\n')
        self.report('b', '2026-12-22', '2026-12-26T02:00:00Z', '20261222,UC1,v1,200,0.02\n20261222,UC1,v2,300,0.1\n')
        self.report('c', '2026-11-20', '2026-12-26T03:00:00Z', '20261120,UC1,v1,400,0.1\n')
        self.report('d', '2026-12-21', '2026-12-26T04:00:00Z', '')
        shown = entry()
        days = {item['day']: (item.get('impressions'), item.get('clicks')) for item in shown['numbers']['days']}
        self.assertEqual((shown['reach'], days['2026-12-20'], days['2026-12-22'], days['2026-12-21'], days['2026-12-19']),
                         ('ready', (1000, 50), (500, 34), (0, 0), (None, None)))
        videos = {item['video']: (item['impressions'], item['clicks']) for item in shown['numbers']['videos']}
        self.assertEqual(videos, {'v1': (1200, 54), 'v2': (300, 30)})                                 # the day before the period is not counted
        self.report('e', '2026-12-20', '2026-12-27T01:00:00Z', '20261220,UC1,v1,1100,0.05\n')          # corrected by YouTube
        self.report('f', '2026-12-23', '2026-12-27T02:00:00Z', '20261223,UC1,v1,1,0\n', host='example.com')
        days = {item['day']: item.get('impressions') for item in entry()['numbers']['days']}
        self.assertEqual((days['2026-12-20'], days['2026-12-22']), (1100, 500))
        self.assertIsNone(self.mine.db.one("SELECT day FROM my_channel_reach WHERE day='2026-12-23'"))   # the token never goes to another site
        self.call('POST', '/remove', {'channel': 'UC1'})
        self.assertIsNone(self.mine.db.one('SELECT day FROM my_channel_reach'))

    def test_covers_do_not_spoil_the_main_numbers(self):
        self.ready()
        off = lambda: HTTPError('u', 403, 'x', {}, io.BytesIO(b'{"error":{"details":[{"reason":"SERVICE_DISABLED"}]}}'))
        for error, state in ((off(), 'off'), (URLError('x'), 'failed')):
            self.refusals = {'/v1/jobs': error}
            self.call('GET', '/signed-in', query=self.sign_in()[0])
            entry = self.call('GET')['channels'][0]
            self.assertEqual((entry['reach'], entry['message'], entry['numbers']['totals']['views']), (state, '', 12))

    def test_a_rate_written_in_per_cent_is_understood(self):
        self.ready()
        self.ordered = True
        self.report('a', '2026-12-20', '2026-12-26T01:00:00Z', '20261220,UC1,v1,1000,5\n20261220,UC1,v2,1000,0.5\n')
        self.call('GET', '/signed-in', query=self.sign_in()[0])
        self.assertEqual([item['clicks'] for item in self.call('GET')['channels'][0]['numbers']['videos']], [50, 5])

    def test_numbers_of_the_first_version_are_asked_for_again(self):
        with self.mine.db.transaction() as conn:
            conn.execute("INSERT INTO my_channels VALUES('UC1','T','{}','ready','',?,NULL)",
                         (json.dumps({'subscribers': 1, 'numbers': {'last': '2026-12-22', 'days': [['2026-12-22', 7]]}}),))
        self.assertIsNone(self.call('GET')['channels'][0]['numbers'])

    def plan(self, **more):
        return self.call('POST', '/plan', {'name': 'Лапы', 'every': 2, 'first': '2026-12-26T18:00', **more})['plans']

    def test_a_plan_is_kept_marked_and_removed(self):
        plan, = self.plan()                                              # works before any key is given
        self.assertEqual((plan['name'], plan['channel'], plan['every'], plan['weekdays'], plan['marks']), ('Лапы', '', 2, [], {}))
        slot = {'id': plan['id'], 'slot': '2099-12-26T18:00'}
        self.assertEqual(self.call('POST', '/plan-mark', {**slot, 'mark': 'ready'})['plans'][0]['marks'], {slot['slot']: 'ready'})
        with patch.object(plans, 'datetime', wraps=plans.datetime) as clock:
            clock.now.return_value = plans.datetime(2099, 1, 1)
            clock.strptime = datetime.strptime
            renamed, = self.plan(id=plan['id'], name='Лапы 2')
            self.assertEqual((renamed['since'], renamed['marks']), (plan['since'], {slot['slot']: 'ready'}))
            changed, = self.plan(id=plan['id'], every=5, weekdays=[5, 1, 1])
        self.assertEqual((changed['every'], changed['weekdays'], changed['since']), (0, [1, 5], '2099-01-01T00:00'))
        self.assertEqual(self.call('POST', '/plan-mark', {**slot, 'mark': ''})['plans'][0]['marks'], {})
        self.assertEqual(self.call('POST', '/plan-drop', {'id': plan['id']})['plans'], [])

    def test_a_wrong_plan_is_refused(self):
        for more in ({'name': ' '}, {'every': 0}, {'every': 366}, {'every': True}, {'every': '2'}, {'weekdays': [0]}, {'weekdays': 'пн'}, {'first': '2026-13-01T18:00'},
                     {'first': None}, {'first': '2026-12-26'}, {'channel': 'UC9'}, {'id': 'none'}):
            with self.subTest(more), self.assertRaises(DomainError):
                self.plan(**more)
        plan, = self.plan()
        for tail, data in (('/plan-mark', {'slot': 'soon', 'mark': 'done'}), ('/plan-mark', {'slot': '2026-12-26T18:00', 'mark': 'maybe'})):
            with self.subTest(data), self.assertRaises(DomainError):
                self.call('POST', tail, {'id': plan['id'], **data})

    def test_youtube_tells_what_is_out_and_what_waits(self):
        self.ready()
        query, _ = self.sign_in()
        self.call('GET', '/signed-in', query=query)
        plan, = self.plan(channel='UC1')
        self.assertEqual(plan['name'], 'Космос <b>')
        def video(name, privacy, length='PT12M', **status):
            return {'id': name, 'snippet': {'title': name, 'publishedAt': '2026-12-24T15:00:00Z'}, 'status': {'privacyStatus': privacy, **status}, 'contentDetails': {'duration': length}}
        self.uploads = [video('out', 'public'), video('small', 'public', 'PT3M'), video('soon', 'private', publishAt='2026-12-26T15:00:00Z'), video('draft', 'private')]
        asked = self.asked
        self.call('POST', '/look')
        self.assertEqual(self.asked, asked)                              # looked at a moment ago, when signing in
        self.mine.looked.clear()
        opened = len(self.opened)
        found = self.call('POST', '/look')['uploads']['UC1']
        self.assertEqual([(item['video'], item['at'], item['public'], item['short']) for item in found],
                         [('out', '2026-12-24T15:00:00Z', True, False), ('small', '2026-12-24T15:00:00Z', True, True), ('soon', '2026-12-26T15:00:00Z', False, False)])
        self.assertEqual(len(self.opened), opened)                       # no profile was opened for it
        self.mine.looked.clear()
        self.refusals['/youtube/v3/playlistItems'] = URLError('down')
        self.assertEqual(self.call('POST', '/look')['uploads']['UC1'], found)
        left = self.call('POST', '/remove', {'channel': 'UC1'})
        self.assertEqual((left['uploads'], left['plans'][0]['channel'], left['plans'][0]['name']), ({}, '', 'Космос <b>'))

    def test_wrong_keys_are_told_and_not_saved(self):
        with self.assertRaisesRegex(DomainError, 'не принял ключ'):
            self.call('POST', '/adspower', {'key': 'wrong-key'})
        with self.assertRaisesRegex(DomainError, 'не тот файл'):
            self.call('POST', '/google', {'client_id': 'x' * 20, 'client_secret': 'y' * 20})
        shown = self.call('GET')
        self.assertEqual((shown['adspower'], shown['google']), (False, False))

    def test_a_channel_without_numbers(self):
        with patch.object(google, '_get', return_value={}):
            self.assertIsNone(google.numbers('a', date(2026, 12, 25))['last'])


if __name__ == '__main__':
    unittest.main()
