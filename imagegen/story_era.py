"""The country and the years of a frame: a genre, a copied sample or a made-up world must not pass for them."""
import re

_SAMPLE = re.compile(r'^\W*стран\w*(?:\W+(?:и\W+)?(?:год\w*|эпох\w*|врем\w*))?\W*$', re.I)
_GENRE = re.compile(r'документал\w*|расследован\w*|детектив\w*|драм\w*|триллер\w*|хроник\w*|биографи\w*|историческ\w*|история|истории|'
                    r'реальн\w*|событи\w*|фильм\w*|рассказ\w*|жанр\w*|криминальн\w*|documentary|drama|thriller|true|crime|history|historical|story|и|в|о|на|and', re.I)
_FANTASY = re.compile(r'фэнтези|fantasy', re.I)
_TRUE_STORY = re.compile(r'документал|историческ\w+ (?:расследован|хроник|драм)|реальн\w+ (?:событи|истори)|documentary|true (?:story|crime)', re.I)
_INVENTED = re.compile(r'фэнтези|fantasy|вымышлен|волшебн|магич|сказ[кч]', re.I)
_SOVIET = re.compile(r'\b(?:СССР|НКВД|ГУЛАГ\w*|советск\w+)\b', re.I)
_WEST = re.compile(r'\b(?:США|америк\w+|британи\w+|англи\w+)\b', re.I)


def told(era):
    """`era` without what names neither a country nor a time; '' when nothing is left."""
    text = ' '.join(str(era or '').split())
    if not text or _SAMPLE.match(text):
        return ''
    return text if re.sub(r'[\W_]+', '', _GENRE.sub(' ', text) if not re.search(r'\d', text) else text) else ''


def of_story(era, project):
    """The era of a saved frame, checked against the story itself; free, for projects broken down earlier."""
    world, text = str(project.get('world') or ''), told(era)
    if _FANTASY.search(text) and _TRUE_STORY.search(world) and not _INVENTED.search(world):
        text = ''
    if not text and era and not _WEST.search(world) and (_SOVIET.search(world) or len(_SOVIET.findall(str(project.get('story') or ''))) > 2):
        return 'СССР'
    return text


def line(show, era, checked):
    """The line for the artist without a world that was refused."""
    return show if _FANTASY.search(checked) or not _FANTASY.search(str(era or '')) else re.sub(
        r'\s*,?\s*(?:в|из)\s+(?:мире\s+)?средневеков\w+\s+фэнтези', '', show, flags=re.I)
