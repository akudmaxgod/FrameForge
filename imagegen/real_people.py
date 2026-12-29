"""Real, documented people in a story: likeness prompts and Wikipedia photos.

The analyzer fills ``real_person`` with the full name of a real person
(empty for fictional characters).  Such characters are portrayed with their
documented likeness instead of an invented "original" face, and their photo
can be taken from Wikidata (the image attached to the person's item).
"""
import io
import re
import json
import urllib.parse
import urllib.request

from .domain import DomainError

WIKIDATA_API = 'https://www.wikidata.org/w/api.php'
FILE_PATH = 'https://commons.wikimedia.org/wiki/Special:FilePath/'
USER_AGENT = 'FrameForge-Studio/2.0 (local desktop app; real-person portrait lookup)'
ALLOWED_HOSTS = ('www.wikidata.org', 'commons.wikimedia.org', 'upload.wikimedia.org', 'thumb.wikimedia.org')
MAX_BYTES = 20 * 1024 * 1024
HUMAN = 'Q5'


# Settings switch «Реальные люди». When off every character is drawn as an
# invented, fictional face, even if the analysis recognised a real person.
_enabled = True


def set_enabled(value):
    global _enabled
    _enabled = value is not False


def enabled():
    return _enabled


def real_name(character):
    if not _enabled:
        return ''
    value = (character or {}).get('real_person') if isinstance(character, dict) else None
    return str(value or '').strip()


def likeness(character):
    """Portrait/scene instruction for a real person, or '' for a fictional one."""
    name = real_name(character)
    if not name:
        return ''
    return (f'This is the real historical person {name}. Depict their documented real likeness as known from '
            'authentic photographs: face shape, eyes, nose, mouth, hairline, hairstyle, glasses and facial hair, '
            'at the age the story shows. Recognizably the same person, not a lookalike or a newly invented face. ')


def any_real(characters):
    return any(real_name(c) for c in characters or () if isinstance(c, dict))


def _allowed(url):
    parsed = urllib.parse.urlparse(url)
    return parsed.scheme == 'https' and (parsed.hostname or '') in ALLOWED_HOSTS


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urljoin(req.full_url, newurl)
        if not _allowed(target):
            raise DomainError('Википедия перенаправила на сторонний адрес.', 502)
        return super().redirect_request(req, fp, code, msg, headers, target)


def _open(url, timeout=20, retries=2):
    if not _allowed(url):
        raise DomainError('Недопустимый адрес фото.', 400)
    import time
    import urllib.error
    opener = urllib.request.build_opener(_SafeRedirect())
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    for attempt in range(retries + 1):
        try:
            return opener.open(request, timeout=timeout)
        except urllib.error.HTTPError as error:
            if error.code != 429 or attempt == retries:
                raise
            # Wikimedia rate limit: wait as asked (capped), then try again.
            try:
                delay = float(error.headers.get('Retry-After') or 0)
            except ValueError:
                delay = 0
            time.sleep(min(max(delay, 2.0 * (attempt + 1)), 10.0))


def _api(params):
    url = WIKIDATA_API + '?' + urllib.parse.urlencode({**params, 'format': 'json'})
    try:
        with _open(url) as response:
            return json.loads(response.read(2 * 1024 * 1024).decode('utf-8'))
    except DomainError:
        raise
    except Exception as error:
        raise DomainError(f'Википедия не ответила: {type(error).__name__}.', 502)


def _claim_values(entity, prop):
    values = []
    for claim in entity.get('claims', {}).get(prop, []):
        value = claim.get('mainsnak', {}).get('datavalue', {}).get('value')
        if isinstance(value, dict):
            value = value.get('id')
        if value:
            values.append(value)
    return values


def _year(entity, prop):
    for claim in entity.get('claims', {}).get(prop, []):
        time = claim.get('mainsnak', {}).get('datavalue', {}).get('value', {}).get('time', '')
        if len(time) > 5:
            return time[1:5]
    return ''


def thumb_url(file_name, width=480):
    return FILE_PATH + urllib.parse.quote(file_name.replace(' ', '_')) + f'?width={int(width)}'


def find_photos(name, limit=6, api=None):
    """People on Wikidata matching ``name`` that have a photo (P18)."""
    api = api or _api
    name = str(name or '').strip()
    if not name:
        return []
    ids = []
    for language in ('ru', 'en'):
        found = api({'action': 'wbsearchentities', 'search': name, 'language': language,
                     'uselang': 'ru', 'type': 'item', 'limit': 10})
        for item in found.get('search', []):
            if item.get('id') and item['id'] not in ids:
                ids.append(item['id'])
        if ids:
            break
    if not ids:
        return []
    entities = api({'action': 'wbgetentities', 'ids': '|'.join(ids[:10]),
                    'props': 'labels|descriptions|claims', 'languages': 'ru|en'}).get('entities', {})
    result = []
    for qid in ids:
        entity = entities.get(qid) or {}
        if HUMAN not in _claim_values(entity, 'P31'):
            continue
        images = _claim_values(entity, 'P18')
        if not images:
            continue
        labels, descriptions = entity.get('labels', {}), entity.get('descriptions', {})
        label = (labels.get('ru') or labels.get('en') or {}).get('value', name)
        description = (descriptions.get('ru') or descriptions.get('en') or {}).get('value', '')
        born, died = _year(entity, 'P569'), _year(entity, 'P570')
        years = f'{born}–{died}' if born and died else born
        result.append({'qid': qid, 'label': label, 'description': description, 'years': years,
                       'file': images[0], 'thumb': thumb_url(images[0])})
        if len(result) >= limit:
            break
    return result


def download_photo(file_name, width=1280):
    """Bytes of a Commons file, normalised to PNG; raises DomainError."""
    file_name = str(file_name or '').strip()
    if not file_name or '/' in file_name or '\\' in file_name:
        raise DomainError('Не указан файл фото.', 400)
    try:
        with _open(thumb_url(file_name, width), timeout=40) as response:
            data = response.read(MAX_BYTES + 1)
    except DomainError:
        raise
    except Exception as error:
        raise DomainError(f'Не удалось скачать фото: {type(error).__name__}.', 502)
    if len(data) > MAX_BYTES:
        raise DomainError('Фото слишком большое.', 413)
    from PIL import Image
    try:
        with Image.open(io.BytesIO(data)) as image:
            image = image.convert('RGB')
            out = io.BytesIO()
            image.save(out, format='PNG')
            return out.getvalue()
    except Exception:
        raise DomainError('Файл из Википедии не является изображением.', 422)


# ---------------------------------------------------------------------------
# Automatic choice: the right person and a photo from the story's years.

COMMONS_API = 'https://commons.wikimedia.org/w/api.php'
YEAR_WINDOW = 15
_NOT_PORTRAIT = re.compile(
    r'\b(?:house|дом|plaque|доска|signature|подпись|cover|обложк|конверт|envelope|stamp|марк|удостоверени|'
    r'telegram|телеграмм|badge|значок|memorial|мемориал|monument|памятник|grave|могил|tomb|bust|бюст|'
    r'street|улиц|title page|book|книг|map|карт|pdf|svg|logo|coin|монет|tif)\b'
    # Stems: any word form counts («плаката», «Plakate», «propaganda poster»).
    r'|(?:poster|plakat|плакат|propagand|пропаганд|агитац|agitat|banner|лозунг|slogan|postcard|открытк|'
    r'newspaper|газет|caricatur|карикатур|cartoon|collage|коллаж|drawing|рисун|engraving|гравюр|lithograph|литограф|'
    # Papers about the person: a school certificate is not their face.
    r'аттестат|диплом|документ|протокол|анкет|рукопис|письм|справк|приказ|автограф|certificate|diploma|document|manuscript|letter|autograph|passport|паспорт|'
    r'leaflet|листовк|flag|флаг|mosaic|мозаик|mural|fresco|фреск|statue|стату|sculpt|скульпт|relief|рельеф)', re.I)


def looks_like_photo(png_bytes):
    """False for posters, flags and printed art: many pixels of loud flat colour.

    Portrait photographs, old or new, are muted; a red Soviet poster is not.
    """
    from PIL import Image
    with Image.open(io.BytesIO(png_bytes)) as image:
        hsv = image.convert('RGB').resize((96, 96)).convert('HSV')
    pixels = list(hsv.getdata())
    loud = sum(1 for _, s, v in pixels if s > 150 and v > 90)
    return loud / len(pixels) < 0.12

_FACES = {}


def has_face(png_bytes, root):
    """Whether a face is seen in the picture; None when this computer cannot tell.

    The same local model that compares faces, on the video card only.
    """
    if 'app' not in _FACES:
        _FACES['app'] = None
        try:
            from pathlib import Path
            from .gpu_runtime import prepare_dlls
            here = Path(__file__).resolve().parent.parent
            folder = next((f for base in (here, Path(root), Path(root) / 'data') if ((f := base / 'models' / 'insightface') / 'models' / 'buffalo_l').is_dir()), None)
            if folder:
                prepare_dlls()
                import onnxruntime
                onnxruntime.preload_dlls()
                if 'CUDAExecutionProvider' in onnxruntime.get_available_providers():
                    from insightface.app import FaceAnalysis
                    app = FaceAnalysis(name='buffalo_l', root=str(folder), allowed_modules=['detection'], providers=['CUDAExecutionProvider'])
                    app.prepare(ctx_id=0, det_size=(640, 640))
                    if all(m.session.get_providers()[0] == 'CUDAExecutionProvider' for m in app.models.values()):
                        _FACES['app'] = app
        except Exception as error:
            import logging
            logging.getLogger(__name__).info('Face check of photos is off: %s', type(error).__name__)
    if _FACES['app'] is None:
        return None
    import numpy as np
    from PIL import Image
    with Image.open(io.BytesIO(png_bytes)) as image:
        pixels = np.asarray(image.convert('RGB'))[:, :, ::-1]
    try:
        return bool(_FACES['app'].get(pixels))
    except Exception:
        return None


_HUNDREDS = {'восемьсот': 800, 'девятьсот': 900}
# Order matters: longer stems first so «девятнадцат» is not read as «девят».
_TENS = (('одиннадцат', 11), ('двенадцат', 12), ('тринадцат', 13), ('четырнадцат', 14), ('пятнадцат', 15),
         ('шестнадцат', 16), ('семнадцат', 17), ('восемнадцат', 18), ('девятнадцат', 19), ('десят', 10),
         ('двадцат', 20), ('тридцат', 30), ('сорок', 40), ('пятидесят', 50), ('пятьдесят', 50),
         ('шестидесят', 60), ('шестьдесят', 60), ('семидесят', 70), ('семьдесят', 70),
         ('восьмидесят', 80), ('восемьдесят', 80), ('девяност', 90))
_UNITS = (('перв', 1), ('одн', 1), ('втор', 2), ('дв', 2), ('трет', 3), ('тр', 3), ('четв', 4), ('четыр', 4),
          ('пят', 5), ('шест', 6), ('седьм', 7), ('сем', 7), ('восьм', 8), ('восем', 8), ('девят', 9))
_WORD_YEAR = re.compile(r'\bтысяч[аиу]\s+(восемьсот|девятьсот)((?:\s+[а-яё]+){0,2})', re.I)


def _stem_value(word, table):
    for stem, value in table:
        if word.startswith(stem):
            return value
    return None


def story_years(text):
    """Calendar years named in a story, as digits or Russian words."""
    text = str(text or '')
    years = [int(y) for y in re.findall(r'(?<!\d)(1[6-9]\d\d|20[0-4]\d)(?!\d)', text)]
    for match in _WORD_YEAR.finditer(text):
        year = 1000 + _HUNDREDS[match[1].lower()]
        words = match[2].lower().split()
        if words and (tens := _stem_value(words[0], _TENS)):
            year += tens
            if tens >= 20 and tens % 10 == 0 and len(words) > 1 and (unit := _stem_value(words[1], _UNITS)):
                year += unit
        elif words and (unit := _stem_value(words[0], _UNITS)):
            year += unit
        years.append(year)
    return years


def target_year(text):
    years = sorted(story_years(text))
    return years[len(years) // 2] if years else None


def _commons_year(value):
    found = re.search(r'(1[6-9]\d\d|20\d\d)', str(value or ''))
    return int(found[1]) if found else None


def _commons_files(category, open_url=None):
    open_url = open_url or (lambda url: json.load(_open(url)))
    url = COMMONS_API + '?' + urllib.parse.urlencode({
        'action': 'query', 'format': 'json', 'generator': 'categorymembers', 'gcmtitle': 'Category:' + category,
        'gcmtype': 'file', 'gcmlimit': 100, 'prop': 'imageinfo', 'iiprop': 'size|extmetadata',
        'iiextmetadatafilter': 'DateTimeOriginal'})
    try:
        pages = (open_url(url).get('query') or {}).get('pages') or {}
    except Exception:
        return []
    files = []
    for page in pages.values():
        info = (page.get('imageinfo') or [{}])[0]
        meta = info.get('extmetadata') if isinstance(info.get('extmetadata'), dict) else {}
        date = meta.get('DateTimeOriginal') if isinstance(meta.get('DateTimeOriginal'), dict) else {}
        files.append({'file': str(page.get('title', '')).split(':', 1)[-1], 'width': info.get('width') or 0,
                      'height': info.get('height') or 0,
                      'year': _commons_year(date.get('value'))})
    return files


MAX_AGE = 100


def _lifetime_years(years, born, died):
    """Story years that fall within a person's life (no death date: at most MAX_AGE)."""
    end = died if died else (born + MAX_AGE if born else None)
    return [y for y in years if (not born or y >= born) and (not end or y <= end + 1)]


def choose_person(name, year=None, api=None):
    """The Wikidata person ``name`` most likely means.

    ``year`` is one story year or a list of them. A person who was alive in
    none of them is a namesake. The chosen person carries ``year``: the story
    year to take their photo from (the most named year of their life, earliest on a tie).
    """
    api = api or _api
    name = str(name or '').strip()
    if not name:
        return None
    ids = []
    for language in ('ru', 'en'):
        found = api({'action': 'wbsearchentities', 'search': name, 'language': language,
                     'uselang': 'ru', 'type': 'item', 'limit': 10})
        ids += [i['id'] for i in found.get('search', []) if i.get('id') and i['id'] not in ids]
        if ids:
            break
    if not ids:
        return None
    entities = api({'action': 'wbgetentities', 'ids': '|'.join(ids[:10]),
                    'props': 'labels|claims', 'languages': 'ru|en'}).get('entities', {})
    for qid in ids:
        entity = entities.get(qid) or {}
        if HUMAN not in _claim_values(entity, 'P31'):
            continue
        born, died = _year(entity, 'P569'), _year(entity, 'P570')
        born, died = int(born) if born else None, int(died) if died else None
        story = [year] if isinstance(year, int) else sorted(int(y) for y in (year or ()))
        alive = _lifetime_years(story, born, died)
        if story and not alive:
            continue  # a namesake who was not alive in the story's years
        labels = entity.get('labels', {})
        names = [v.get('value', '') for v in (labels.get('ru'), labels.get('en')) if v]
        return {'qid': qid, 'label': names[0] if names else name, 'names': names, 'born': born, 'died': died,
                'year': min(alive, key=lambda y: (-alive.count(y), y)) if alive else None,
                'images': _claim_values(entity, 'P18'), 'category': (_claim_values(entity, 'P373') or [''])[0]}
    return None


def photo_candidates(person, year=None, files=None):
    """Photos of ``person`` ordered by closeness to ``year``; far-off years are dropped.

    An undated main photo is used only when the story names no year.
    """
    surnames = {n.split()[-1].casefold()[:6] for n in person.get('names', []) if n.split()}
    rows = list(files if files is not None else (_commons_files(person['category']) if person.get('category') else []))
    main = set(person.get('images', []))
    known = {r['file'] for r in rows}
    rows += [{'file': f, 'width': 0, 'height': 0, 'year': _commons_year(f)} for f in main if f not in known]
    chosen = []
    for row in rows:
        title = row['file']
        lowered = title.casefold()
        # «Name - Work title» and quoted titles are book covers, paintings or posters.
        if (not re.search(r'\.(?:jpe?g|png)$', lowered) or _NOT_PORTRAIT.search(lowered)
                or re.search(r' - |«|"', title)):
            continue
        if row['file'] not in main and not any(s and s in lowered for s in surnames):
            continue
        if row['width'] and row['height'] and not (1.1 <= row['height'] / row['width'] <= 1.7 and row['height'] >= 500):
            continue  # square and wide shots are usually crowds; tiny files make a poor face reference
        photo_year = row['year']
        if year:
            if photo_year is None or abs(photo_year - year) > YEAR_WINDOW:
                continue
            distance = abs(photo_year - year)
        else:
            distance = 0 if row['file'] in main else 1
        # Years within one five-year step count as equal; then a cropped
        # portrait, the main Wikidata photo and a larger file win.
        chosen.append((distance // 5, 'cropped' not in lowered, row['file'] not in main, -(row['height'] or 0), title))
    return [c[-1] for c in sorted(chosen)]
