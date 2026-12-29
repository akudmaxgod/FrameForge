"""Stable fictional visual choices, subordinate to supplied character facts."""
import hashlib
import re

HAIR = (
 'short tight curls', 'short swept-back hair', 'short side-parted hair',
 'a tousled angular fringe', 'a close cropped haircut', 'a soft wavy fringe',
 'short spiky hair', 'neatly combed flat hair', 'a rounded curly crop',
 'a long side-swept fringe', 'short center-parted hair', 'a short wavy quiff')
FEMALE_HAIR = (
 'a short straight bob', 'a low bun', 'a shoulder-length wavy cut',
 'a single loose braid', 'a short curly crop', 'a straight chin-length bob',
 'a high bun', 'long straight hair tucked behind the ears', 'a short pixie cut',
 'a low ponytail', 'a wavy side-parted bob', 'a short asymmetrical fringe')
COLORS = ('dark brown','chestnut brown','black','dark blond','auburn','sandy brown')
BROWS = ('short straight eyebrows','gently arched eyebrows','thick level eyebrows',
         'thin angled eyebrows','short curved eyebrows','wide softly sloping eyebrows')
PALETTE = ('muted slate blue','dark olive','warm charcoal','dusty burgundy',
           'muted ochre','deep brown','soft sage green','dark teal')
CLOTHES = ('a narrow pointed collar','a small rounded collar','a plain collarless neckline',
           'a high simple collar','a small open collar','a narrow V neckline')

# Warm Lamplight figures are told apart by a plain silhouette and clothing color.
# Curls, tousled strands and ochre clothes broke that style and are not offered.
# The crowd is bald, so a named person is always recognized by the hair.
WARM_HAIR = (
 'very short hair as one flat solid cap shape',
 'side-parted hair as one flat solid shape', 'swept-back hair as one flat solid shape')
WARM_FEMALE_HAIR = (
 'a chin-length bob as one flat solid shape', 'a low bun as one flat solid shape',
 'a short straight bob as one flat solid shape', 'a high bun as one flat solid shape',
 'a low ponytail as one flat solid shape', 'long straight hair as one flat solid shape')
WARM_COLORS = ('dark brown','chestnut brown','black','ash blond','auburn','gray-brown')
WARM_PALETTE = ('brick red','olive green','deep teal','burgundy','slate blue','dark green')
WARM_CLOTHES = ('a plain long coat','a plain long coat and a simple scarf','a plain buttoned jacket',
                'a plain high-collar coat','a simple loose sweater','a plain buttoned coat')

_LOOK = re.compile(r'волос|прич[её]ск|лыс|пучок|усы|усат|бород|очк|кепк|шапк|шляп|плат[оь]|косынк|шарф|одежд|пальто|куртк|пуховик|халат|рубаш|свитер|'
                   r'костюм|форм[аеуы]|фартук|жилет|hair|bald|beard|moustache|glasses|cap|hat|scarf|coat|jacket|shirt|dress|apron|uniform',re.I)

def portrait_look(snapshot, limit=260):
    """Words the chosen portrait was made from, so that every frame repeats the same look."""
    stated=[c.strip(' ,') for c in re.split(r'[.!?;]',str(snapshot.get('character_description') or '')) if _LOOK.search(c)]
    # Clothes separate people best, so they come first; eyebrows change with emotion.
    made=[f for f in (snapshot.get('appearance_design') or {}).get('features') or [] if 'eyebrow' not in f]
    return shorten_look('; '.join([*stated,*reversed(made)]),limit)

def shorten_look(look, limit):
    parts=[]
    for part in str(look or '').split('; '):
        if part and len('; '.join([*parts,part]))<=limit:
            parts.append(part)
    return '; '.join(parts)

_WORKER = re.compile(r'\b(?:работни|сотрудни|касси|продав|официант|повар|врач|медсест|охранни|полицейск|курьер|водител|строител|'
                     r'cashier|clerk|worker|seller|waiter|cook|doctor|nurse|guard|police|driver)',re.I)

def appearance_design(character, gender=None, warm=False, place=None):
    identity=str(character.get('description') or '')
    key=str(character.get('id') or character.get('name') or identity)
    digest=hashlib.sha256(('cast-design/1:'+key).encode()).digest()
    # Facts win per feature: do not overwrite an explicitly described haircut,
    # facial detail or costume, and never invent eyewear, facial hair or age.
    parts=[]
    if not re.search(r'волос|прич[её]ск|лыс|кос[аыу]|пучок|hair|bald|braid|ponytail',identity,re.I):
        female=(gender or {}).get('value')=='female'
        styles=(WARM_FEMALE_HAIR if female else WARM_HAIR) if warm else FEMALE_HAIR if female else HAIR
        colors=WARM_COLORS if warm else COLORS
        hair=styles[(digest[1] if place is None else place)%len(styles)]
        parts.append(hair+', '+colors[(digest[0] if place is None else place)%len(colors)] if warm else colors[digest[0]%len(colors)]+' '+hair)
    if not re.search(r'бров|eyebrow',identity,re.I):
        parts.append(BROWS[digest[2]%len(BROWS)])
    if not re.search(r'одежд|жилет|пальто|халат|плать|рубаш|костюм|форм[аеыу]|coat|shirt|vest|dress|uniform',identity,re.I):
        # Neighbors in the cast list never share a color, or two people look like one.
        color=WARM_PALETTE[(digest[3] if place is None else place)%len(WARM_PALETTE)]
        clothes='simple work clothes of the job' if _WORKER.search(f"{character.get('name') or ''} {identity}") else WARM_CLOTHES[digest[4]%len(WARM_CLOTHES)]
        parts.append(clothes+' in '+color if warm else
                     PALETTE[digest[3]%len(PALETTE)]+' clothing with '+CLOTHES[digest[4]%len(CLOTHES)])
    prompt=('Individual visual design: '+ '; '.join(parts)+'. ' if parts else '')
    prompt+=('These are fictional appearance choices only where identity data leaves the feature unspecified. '
             'Keep the stated age, gender and period. Preserve a distinct hair silhouette and clothing palette; '
             'do not use a generic identical doctor design or add a white coat merely because the role is doctor.')
    return {'version':'cast-design/2-warm' if warm else 'cast-design/1','signature':digest.hex()[:16],'features':parts,'prompt':prompt}
