"""Channels that took off: judged by views and repeated hits, because subscribers always come later."""
import statistics
from datetime import date

from .verdict import HIT_VIEWS, REPEAT_HITS, is_fresh_hit, is_newcomer, short, upload_hits

SHORT_SECONDS = 180     # shorter uploads are Shorts: another audience and other numbers
YOUNG_VIDEO_DAYS = 3    # a video that is still collecting its first views says nothing about the usual level
MIN_BASE = 3            # videos needed to know what is usual for the channel
USUAL_FLOOR = 500       # below it the multiplier turns into a meaningless "x385"
FRESH_DAYS = 90         # a breakout is what happens now
MIN_HIT_SHARE = .1      # three hits among two hundred videos are luck, not a breakout
REVIVED_DAYS = 60
REVIVED_TIMES = 3
KINDS = ('взлетел', 'ожил', 'первый выстрел')
# Share of its 30-day views that a video usually has by day N; lets a week-old video be compared with a month-old
# one. The curve is published by the open project pandich93/youtube-niche-finder (MIT).
MATURITY = ((0, .2), (1, .35), (2, .45), (3, .52), (5, .61), (7, .68), (10, .75), (14, .82), (21, .91), (30, 1.))


def maturity(age):
    for (left, low), (right, high) in zip(MATURITY, MATURITY[1:]):
        if age < right:
            return low + (high - low) * max(age - left, 0) / (right - left)
    return 1.


def video_age(upload):
    published = upload.get('published')
    return (date.today() - date.fromisoformat(published[:10])).days if published else None


def long_uploads(channel):
    return [u for u in channel.uploads if not 0 < (u.get('duration') or 0) < SHORT_SECONDS]


def usual_views(channel, video_id=None):
    """What an ordinary long video of the channel gets, the judged video itself excluded. None: too few videos."""
    values = [u.get('views') or 0 for u in long_uploads(channel) if u['id'] != video_id
              and (video_age(u) is None or video_age(u) >= YOUNG_VIDEO_DAYS)]
    return max(int(statistics.median(values)), USUAL_FLOOR) if len(values) >= MIN_BASE else None


def _dated(channel):
    """(age, views the video is on the way to), newest first; videos of the first days are left out."""
    known = [(video_age(u), u.get('views') or 0) for u in long_uploads(channel) if u.get('published')]
    return [(age, views / maturity(age)) for age, views in sorted(known) if age >= YOUNG_VIDEO_DAYS]


def trend(channel):
    """Are the latest videos doing better than the ones before them?"""
    level = [views for _, views in _dated(channel)]
    latest, before = level[:5], level[5:15]
    if len(before) < MIN_BASE:
        return None
    change = statistics.median(latest) / max(statistics.median(before), 1)
    return 'растёт' if change >= 1.5 else 'остывает' if change <= .5 else 'держится'


def _revived(channel):
    dated = _dated(channel)
    recent = [views for age, views in dated if age <= REVIVED_DAYS]
    before = [views for age, views in dated if age > REVIVED_DAYS][:20]
    if len(recent) < 4 or len(before) < 5:
        return ''
    now, then = statistics.median(recent), max(statistics.median(before), USUAL_FLOOR)
    fresh_hits = [u for u in upload_hits(channel) if u.get('published') and video_age(u) <= REVIVED_DAYS]
    if now < REVIVED_TIMES * then or len(fresh_hits) < REPEAT_HITS:
        return ''
    return (f'старый канал, но за 2 месяца обычный ролик вырос с {short(int(then))} '
            f'до {short(int(now))} просмотров (в {now / then:.0f} раз)')


def find_breakout(channel, rules, by_size=''):
    """(kind, reason), or None. by_size: the channel already passed the subscribers/total views rule."""
    latest = [u for u in long_uploads(channel) if is_fresh_hit(u, FRESH_DAYS)]
    hits = sorted((u for u in latest if (u.get('views') or 0) >= HIT_VIEWS), key=lambda u: -u['views'])
    # Subscribers and total views may come from Shorts alone, so a long hit is required in any case.
    if not hits:
        return None
    # Videos of the first days have not had their chance yet: they do not spoil the share.
    tried = [u for u in latest if u in hits or video_age(u) is None or video_age(u) >= YOUNG_VIDEO_DAYS]
    system = len(hits) >= REPEAT_HITS and len(hits) / len(tried) >= MIN_HIT_SHARE
    if channel.age_days is None or is_newcomer(channel, rules):
        if system or by_size:
            age = f', каналу {channel.age_days} дн.' if channel.age_days is not None else ''
            found = f'роликов от {short(HIT_VIEWS)} просмотров: {len(hits)} из {len(tried)}{age}' if system else ''
            # Without the age an old channel cannot be told from a new one, so only its size counts.
            if channel.age_days is not None or by_size:
                return 'взлетел', '; '.join(filter(None, (found, by_size)))
        elif channel.age_days is not None:
            return 'первый выстрел', (f'ролик набрал {short(hits[0]["views"])} просмотров на канале, '
                                      f'которому {channel.age_days} дн.; удачных роликов {len(hits)} из {len(tried)}')
        return None
    if (channel.subs or 0) < rules.big_subs:
        reason = _revived(channel)
        if reason:
            return 'ожил', reason
    return None


def views_per_day(channel, rules):
    """Views of long videos per day: since the launch for a new channel, for two months for an old one."""
    uploads, age = long_uploads(channel), channel.age_days
    if age is None:
        return None
    if not is_newcomer(channel, rules):
        if not any(u.get('published') for u in uploads):
            return None
        uploads = [u for u in uploads if u.get('published') and video_age(u) <= REVIVED_DAYS]
        age = REVIVED_DAYS
    return round(sum(u.get('views') or 0 for u in uploads) / max(age, 1))


def views_per_subscriber(channel):
    """High: YouTube itself recommends the videos, the channel does not live on its old audience."""
    best = upload_hits(channel)
    return round(best[0]['views'] / channel.subs, 1) if best and channel.subs else None


def top_hits(channel, count=3, first=lambda upload: False):
    """The best hits; those accepted by `first` (on the topic of the search) go ahead of the rest."""
    return [{'Название': u['title'], 'Просмотры': u['views'], 'Дата': (u.get('published') or '')[:10] or None,
             'Ссылка на видео': 'https://www.youtube.com/watch?v=' + u['id']}
            for u in sorted(upload_hits(channel), key=lambda u: not first(u))[:count]]
