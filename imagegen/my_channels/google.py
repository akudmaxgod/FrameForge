"""Sign-in of a channel owner (read only) and the numbers YouTube gives to the owner."""
import base64
import csv
import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from ..domain import DomainError

SCOPES = ('https://www.googleapis.com/auth/youtube.readonly', 'https://www.googleapis.com/auth/yt-analytics.readonly')
TOKEN = 'https://oauth2.googleapis.com/token'
DAYS = 28
SHORT = 180                 # seconds: YouTube calls longer ones ordinary videos
DAILY = 'views,estimatedMinutesWatched,averageViewPercentage,subscribersGained,subscribersLost'


class SignInExpired(DomainError):
    pass


class ApiOff(DomainError):
    pass


def _reason(error):
    try:
        reply = json.loads(error.read(100_000)).get('error')
        if isinstance(reply, str):
            return reply
        names = [item.get('reason') for item in [*(reply.get('details') or []), *(reply.get('errors') or [])]]
        return next((name for name in names if name), '')
    except Exception:
        return ''


def _call(request, read=lambda data: json.loads(data or b'{}')):
    """The text of a refusal is never shown: only its known kinds are told in our own words."""
    try:
        with urlopen(request, timeout=30) as reply:
            return read(reply.read(32_000_000))
    except HTTPError as error:
        reason = _reason(error)
        if reason == 'invalid_grant' or error.code == 401 and reason != 'invalid_client':
            raise SignInExpired('Вход в Google истёк. Нажмите «Войти снова».') from None
        if reason in ('invalid_client', 'unauthorized_client'):
            raise DomainError('Google не узнал программу. Загрузите файл доступа из Google Cloud ещё раз.') from None
        if reason in ('accessNotConfigured', 'SERVICE_DISABLED'):
            raise ApiOff('В проекте Google Cloud включите YouTube Data API v3 и YouTube Analytics API, '
                              'подождите пару минут и нажмите «Обновить».') from None
        if reason in ('insufficientPermissions', 'ACCESS_TOKEN_SCOPE_INSUFFICIENT'):
            raise DomainError('Не хватает разрешений. Войдите снова и отметьте оба пункта.') from None
        if reason in ('quotaExceeded', 'rateLimitExceeded', 'userRateLimitExceeded', 'RATE_LIMIT_EXCEEDED') or error.code == 429:
            raise DomainError('Кончился лимит запросов Google. Повторите позже.', 429) from None
        raise DomainError(f'Google отказал (код {error.code}). Повторите позже.', 502) from None
    except (OSError, HTTPException):
        raise DomainError('Google не ответил. Повторите через минуту.', 502) from None
    except ValueError:
        raise DomainError('Google прислал непонятный ответ. Повторите позже.', 502) from None


def _post(url, values):
    return _call(Request(url, data=urlencode(values).encode(), headers={'Content-Type': 'application/x-www-form-urlencoded'}))


def _get(url, access, **params):
    return _call(Request(url + '?' + urlencode(params), headers={'Authorization': 'Bearer ' + access}))


def sign_in_url(client_id, redirect, state, verifier):
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    return 'https://accounts.google.com/o/oauth2/v2/auth?' + urlencode({
        'client_id': client_id, 'redirect_uri': redirect, 'response_type': 'code', 'scope': ' '.join(SCOPES), 'state': state,
        'code_challenge': challenge, 'code_challenge_method': 'S256', 'access_type': 'offline', 'prompt': 'consent select_account'})


def exchange(client, code, redirect, verifier):
    """(refresh token, access token)."""
    reply = _post(TOKEN, {**client, 'code': code, 'code_verifier': verifier, 'redirect_uri': redirect,
                          'grant_type': 'authorization_code'})
    if not set(SCOPES) <= set((reply.get('scope') or '').split()):
        raise DomainError('Не хватает разрешений. Повторите вход и отметьте оба пункта.')
    if not reply.get('refresh_token') or not reply.get('access_token'):
        raise DomainError('Google не дал постоянный доступ. Повторите вход.')
    return reply['refresh_token'], reply['access_token']


def refresh(client, token):
    access = _post(TOKEN, {**client, 'refresh_token': token, 'grant_type': 'refresh_token'}).get('access_token')
    if not access:
        raise DomainError('Google прислал непонятный ответ. Повторите позже.', 502)
    return access


def revoke(token):
    _post('https://oauth2.googleapis.com/revoke', {'token': token})


def channel(access):
    items = _get('https://www.googleapis.com/youtube/v3/channels', access, part='snippet,statistics', mine='true').get('items')
    if not items:
        raise DomainError('В этом аккаунте Google нет канала YouTube. Войдите снова и выберите сам канал.')
    numbers = items[0].get('statistics') or {}
    return {'id': items[0]['id'], 'title': items[0]['snippet']['title'][:200],
            'subscribers': None if numbers.get('hiddenSubscriberCount') else int(numbers.get('subscriberCount') or 0)}


def _seconds(text):
    found = re.fullmatch(r'P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?', text or '')
    return sum(int(part or 0) * size for part, size in zip(found.groups(), (86400, 3600, 60, 1))) if found else 0


def uploads(access):
    """The newest videos of the channel, those waiting for their hour included: [{video, title, at, public, short}]."""
    base = 'https://www.googleapis.com/youtube/v3/'
    items = _get(base + 'channels', access, part='contentDetails', mine='true').get('items') or []
    place = items and ((items[0].get('contentDetails') or {}).get('relatedPlaylists') or {}).get('uploads')
    if not place:
        return []
    listed = _get(base + 'playlistItems', access, part='contentDetails', playlistId=place, maxResults=50).get('items') or []
    if not listed:
        return []
    found = []
    for item in _get(base + 'videos', access, part='snippet,status,contentDetails', id=','.join(row['contentDetails']['videoId'] for row in listed)).get('items') or []:
        status, about = item.get('status') or {}, item.get('snippet') or {}
        public = status.get('privacyStatus') == 'public'
        at = about.get('publishedAt') if public else status.get('publishAt')
        if at:                      # a private draft has no hour yet
            found.append({'video': item['id'], 'title': (about.get('title') or '')[:200], 'at': at, 'public': public,
                          'short': 0 < _seconds((item.get('contentDetails') or {}).get('duration')) <= SHORT})
    return found


def _report(access, start, end, metrics, **more):
    reply = _get('https://youtubeanalytics.googleapis.com/v2/reports', access, ids='channel==MINE',
                 startDate=start.isoformat(), endDate=end.isoformat(), metrics=metrics, **more)
    names = [column['name'] for column in reply.get('columnHeaders') or []]
    return [dict(zip(names, row)) for row in reply.get('rows') or []]


def numbers(access, today=None):
    """The last 28 days YouTube has already counted and the 28 before them; `last` is None when there is nothing yet."""
    today = today or date.today()
    days = _report(access, today - timedelta(2 * DAYS + 6), today, DAILY, dimensions='day', sort='day')
    for _ in range(3):                                      # the last days YouTube has not counted yet
        if days and not days[-1]['views']:
            days.pop()
    if not days:
        return {'first': None, 'last': None, 'days': [], 'totals': {}, 'videos': []}
    last = date.fromisoformat(days[-1]['day'])
    first = last - timedelta(DAYS - 1)
    seen, names = {row['day']: row for row in days}, DAILY.split(',')
    line = [{'day': day, **{name: seen.get(day, {}).get(name, 0) for name in names}}
            for day in ((last - timedelta(n)).isoformat() for n in reversed(range(2 * DAYS)))]
    totals = _report(access, first, last, 'views,averageViewDuration,averageViewPercentage,subscribersGained,subscribersLost')
    videos = _report(access, first, last, 'views,averageViewDuration,averageViewPercentage', dimensions='video', sort='-views', maxResults=50)
    names = {}
    if videos:
        found = _get('https://www.googleapis.com/youtube/v3/videos', access, part='snippet', id=','.join(row['video'] for row in videos))
        names = {item['id']: item['snippet'] for item in found.get('items') or []}
    return {'first': first.isoformat(), 'last': last.isoformat(), 'days': line, 'totals': totals[0] if totals else {},
            'videos': [{**row, 'title': names.get(row['video'], {}).get('title', 'Ролик удалён или закрыт')[:200],
                        'published': names.get(row['video'], {}).get('publishedAt', '')[:10]} for row in videos]}


REPORTS, REACH = 'https://youtubereporting.googleapis.com/v1/', 'channel_reach_basic_a1'


def _download(access, report):
    """[(video, impressions, click-through rate as Google writes it)] of one day; empty for a day without impressions."""
    url = report['downloadUrl']
    if urlsplit(url).scheme != 'https' or urlsplit(url).hostname != urlsplit(REPORTS).hostname:
        raise DomainError('Google прислал непонятный ответ. Повторите позже.', 502)      # the token goes only to Google
    text = _call(Request(url, headers={'Authorization': 'Bearer ' + access}), lambda data: data.decode('utf-8-sig'))
    return [(row['video_id'], int(float(row['video_thumbnail_impressions'] or 0)), float(row['video_thumbnail_impressions_ctr'] or 0))
            for row in csv.DictReader(text.splitlines()) if row.get('video_id')]


def reach(access, after=''):
    """[(day, made, rows)] of the reports made after the last known one, oldest first. The first call orders them for the future:
    YouTube makes one report a day, the first within two days, together with the 30 days before."""
    jobs = _get(REPORTS + 'jobs', access).get('jobs') or []
    job = next((item['id'] for item in jobs if item.get('reportTypeId') == REACH), None)
    if not job:
        _call(Request(REPORTS + 'jobs', data=json.dumps({'reportTypeId': REACH, 'name': 'Mirage'}).encode(),
                      headers={'Authorization': 'Bearer ' + access, 'Content-Type': 'application/json'}))
        return []
    reports, page = [], ''
    for _ in range(10):
        answer = _get(f'{REPORTS}jobs/{job}/reports', access, pageSize=100, **({'createdAfter': after} if after else {}), **({'pageToken': page} if page else {}))
        reports += answer.get('reports') or []
        page = answer.get('nextPageToken')
        if not page:
            break
    reports = sorted((item for item in reports if item['createTime'] > after), key=lambda item: item['createTime'])

    def load(report):
        try:
            return report['startTime'][:10], report['createTime'], _download(access, report)
        except (DomainError, KeyError, ValueError):
            return None
    found = []
    with ThreadPoolExecutor(4) as pool:
        for item in pool.map(load, reports):
            if item is None:            # what comes after it is taken the next time, so that no day is lost
                break
            found.append(item)
    return found
