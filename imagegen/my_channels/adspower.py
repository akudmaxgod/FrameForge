"""The local program AdsPower: the list of its profiles and a page opened in one of them."""
import json
import time
from http.client import HTTPException
from urllib.parse import quote
from urllib.request import ProxyHandler, Request, build_opener

from ..domain import DomainError

ADDRESS = 'http://127.0.0.1:50325'
PAGE, MAX_PAGES = 100, 10
_local = build_opener(ProxyHandler({}))      # a program on this computer is never asked through a proxy


def _send(url, method='GET', body=None, key='', timeout=20):
    request = Request(url, method=method, data=None if body is None else json.dumps(body).encode(),
                      headers={'Content-Type': 'application/json', **({'Authorization': 'Bearer ' + key} if key else {})})
    with _local.open(request, timeout=timeout) as reply:
        return json.loads(reply.read(8_000_000))


def _ask(path, body, key, timeout=20):
    try:
        reply = _send(ADDRESS + path, 'POST', body, key, timeout)
    except (OSError, HTTPException, ValueError):
        raise DomainError('AdsPower не отвечает. Запустите его и войдите в аккаунт.', 502) from None
    if not isinstance(reply, dict) or reply.get('code') != 0:
        text = str(reply.get('msg') if isinstance(reply, dict) else '').lower()
        if 'api-key' in text or 'api key' in text or 'apikey' in text:
            raise DomainError('AdsPower не принял ключ API. Скопируйте его в настройках AdsPower ещё раз.')
        if 'too many' in text:
            raise DomainError('AdsPower просит не спешить. Повторите через несколько секунд.', 429)
        # The text itself is not shown: it may name a proxy or a login.
        raise DomainError('AdsPower отказал. Проверьте, что профиль существует и ваш тариф разрешает API.', 502)
    return reply.get('data') or {}


def profiles(key):
    """[{id, number, name, group, country, proxy}]. Logins and proxies also come in the answer; they are dropped here."""
    found = {}
    for page in range(1, MAX_PAGES + 1):
        if page > 1:
            time.sleep(1.1)                  # the list may be asked for once a second
        items = _ask('/api/v2/browser-profile/list', {'page': page, 'limit': PAGE, 'page_size': PAGE}, key).get('list') or []
        fresh = {str(item['profile_id']): {'id': str(item['profile_id']), 'number': str(item.get('profile_no') or ''),
                                           'name': str(item.get('name') or '')[:100],
                                           'group': str(item.get('group_name') or '')[:100],
                                           'country': str(item.get('ip_country') or '').upper()[:3],
                                           'proxy': (item.get('user_proxy_config') or {}).get('proxy_soft', 'no_proxy') != 'no_proxy'}
                 for item in items if item.get('profile_id') and str(item['profile_id']) not in found}
        found.update(fresh)
        if not fresh or len(items) < PAGE:
            break
    return list(found.values())


def open_page(key, profile, url):
    """Starts the profile, or takes the running one, and opens a new tab in it."""
    data = _ask('/api/v2/browser-profile/start', {'profile_id': profile}, key, 90)
    try:
        _send(f'http://127.0.0.1:{int(data["debug_port"])}/json/new?{quote(url, safe="")}', 'PUT')
    except (OSError, HTTPException, KeyError, TypeError, ValueError):
        raise DomainError('Профиль открылся, а страница в нём нет. Скопируйте ссылку и откройте её в профиле сами.', 502) from None
