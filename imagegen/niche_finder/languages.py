"""Languages of the niche search: which titles belong to the chosen one and how its viewers type queries."""
import re
from dataclasses import dataclass

# Any Cyrillic letter of Russian counts, exactly as before other languages appeared.
CYR = re.compile(r"[а-яё]", re.I)
UKR_ONLY = re.compile(r"[іїєґ]", re.I)
RUSSIAN_WORD = re.compile(r"[a-zа-яё0-9]+", re.I)
ANY_WORD = re.compile(r"[^\W_]+")
POSSESSIVE = re.compile(r"['’]s")    # «Rome's»: its «s» is a word of its own in Czech and Polish
# Letters of alphabets that none of the Latin languages uses.
OTHER_SCRIPT = re.compile(r"[\u0370-\u03ff\u0400-\u052f\u0530-\u1cff\u2e80-\ud7ff\uf900-\ufaff]")

RUSSIAN_STOPWORDS = """
это как что для так все его она они был была были быть или если чем при про над
под без уже еще ещё тот эта эти этот того тоже только когда где кто там тут вот
очень даже всех всего себя свой своя свои свою может можно нужно надо будет почему
зачем какой какая какие какое который которая которые него неё нее них ним ними
после перед через между также почти всегда никогда сегодня теперь просто самый самая
the and for with you your this that from what how why are was were
"""

# Words without a topic of their own. People cannot write a title without them, so they tell the language as well.
STOPWORDS = {
    'en': """the of and to in is a an for on with that this it as was are were be by from at or not have has had he
        she they you we his her their your my our who what why how when where which will can could would should
        do does did all one no more most than then there about into over after before out up just only never
        ever every inside him them its if but so these those new first last through day got get been being
        because without""",
    'de': """der die das und ist in den von zu mit sich des auf für nicht ein eine einen einem einer eines es im dem
        auch als an nach wie er sie ich wir ihr bei aus am war waren wird werden wurde wurden so was warum wieso
        wer wo wann nur noch über unter vor zum zur durch kein keine keinen mehr oder aber wenn dass haben hat
        hatte sind sein seine seinen ihre ihren diese dieser dieses diesen gegen ohne bis um alle alles jeder
        immer nie wirklich deine dein mich dich dir denen dessen deren welche erst jetzt
        dann etwas habe doch schon viel viele hier dort beim einmal damit dabei noch heute ganz""",
    'es': """el la los las de del y en que un una unos por para con no es se lo su sus al como más pero fue son era
        eran está están este esta estos estas ese esa eso esto cómo qué quién cuál dónde cuándo porque sin sobre
        entre hasta desde muy ya todo todos toda todas nunca siempre cuando donde hay ser tu te me mi nos si sí
        nadie nada después antes contra también hizo tiene""",
    'pl': """w i na z to jest się nie do że o jak dlaczego co kto gdzie kiedy ale po za od przez dla czy tak tylko
        ten ta te tym tego tej ich jego jej są był była było były być może już jeszcze bez pod nad przed przy ze
        we które który która których oraz lub więcej nigdy zawsze wszystko każdy nikt nic swoje mnie ci cię tych
        ile jaki jakie""",
    'pt': """o a os as de do da dos das e em no na nos nas um uma uns umas que para por com não é se ao aos à como
        mais mas foi são era está estão este esta esse essa isso isto quem qual onde quando porque sem sobre
        entre até desde muito já tudo todos toda todas nunca sempre você vocês seu sua seus suas ele ela eles
        meu minha pelo pela pelos ser ter tem ninguém nada depois antes também quase nenhum nenhuma cada ainda
        foram essas esses""",
    'fr': """le la les de des du et en un une est que qui dans pour pas sur au aux avec ce cette ces il elle ils
        elles je tu nous vous se sa son ses leur leurs plus ne par mais ou où comment pourquoi quand quoi quel
        quelle sont était étaient être avoir ont fait faire sans sous entre jusque très tout tous toute toutes
        jamais toujours rien personne votre vos mon ma mes après avant contre aussi si deux l d""",
    'tr': """ve bir bu ne neden nasıl için ile da de mi mı mu mü en çok daha var yok gibi kadar sonra önce olan oldu
        olarak değil ama ya o şu her hiç kim nerede hangi niye kendi onun onu biz siz sen ben bizim sizin içinde
        üzerine tek iki böyle artık bütün tüm""",
    'it': """il lo la i gli le di del della dei degli delle e è in che un una uno per con non si da dal dalla al alla
        nel nella nei sul sulla come più ma sono era erano questo questa questi queste quello quella chi cosa
        perché quando dove senza tra fra fino molto già tutto tutti tutta tutte mai sempre suo sua suoi mio tuo
        ha hanno essere fatto nessuno niente dopo prima anche ecco così""",
}
# Frequent words of titles that do carry the topic: signs of the language, but never thrown away as empty.
TOPICAL = {
    'en': """people world life time years found lost story case city cities secret secrets history mystery money
        ancient abandoned man woman crime""",
    'de': """welt leben jahre jahren geheimnis deutsch deutschland doku geschichte damals stadt städte mord mordfall
        verbrechen familie mutter vater geld dokumentation""",
    'es': """hombre mujer años mundo vida día historia ciudad ciudades caso casos secreto secretos dinero misterio
        esposa hijos""",
    'pl': """świat świata życie lat rok historia historie polsce polski prawda miasto miasta tajemnica tajemnice
        pieniądze zbrodnia sprawa""",
    'pt': """história vida mundo anos dia homem mulher cidade cidades segredo segredos dinheiro mistério crime""",
    'fr': """vie monde ans jour homme femme histoire affaire vraie ville villes argent secret secrets mystère""",
    'tr': """dünyanın dünya tarihi tarihin hayat yıl yıllık gün gerçek gizli büyük zaman şehir şehri insan insanlar
        adam kadın hikaye hikayesi hikayeleri para zengin zenginler belgeseli belgesel cinayeti cinayet antik""",
    'it': """vita mondo anni giorno uomo donna storia storie città segreto segreti soldi mistero caso ricchi""",
}
# Languages the search does not offer. Without them a Swedish title would pass for a German one.
OTHERS = {
    'nl': """de het een van en in is op te dat die niet met voor zijn was waarom hoe wat wie waar werd deze dit aan
        door naar ook maar uit over na geen meer hij zij wij jij je ik nog bij om er stad geschiedenis wereld
        leven verlaten oorlog nederland""",
    'sv': """och att det som en på är av för med den till inte om ett men var jag sig från hur varför vad när där här
        blev efter över under han hon vi du staden städer historia världen livet sverige övergavs""",
    'da': """og at det som en på er af for med den til ikke et men var jeg sig fra hvor hvorfor hvordan hvad når der
        her blev efter over under han hun vi du byen historie verden livet danmark forladt ble norge""",
    'ro': """de ce și a al ale cu nu pe la un o în din este sunt au fost care cum pentru mai acest această acestui
        oraș orașul viața lume istoria dacă după când cine unde lui""",
    'cs': """a v na je se že to jak proč co kdo kde když ale pro od do po z ze s jsou byl byla bylo tento tato jeho
        její města město svět život historie římané opustili který která které""",
    'hu': """a az és hogy nem egy miért hogyan mi ki hol mikor volt van ezt azt ez de is meg el már csak még amikor
        után város várost világ élet története magyar""",
    'id': """yang di dan ini itu dengan untuk dari tidak kenapa mengapa bagaimana apa siapa ada akan pada ke dalam
        oleh kota sejarah dunia orang kerajaan hilang kisah cerita adalah penduduknya paling""",
    'vi': """và của là có không những các một trong cho tại sao như thế nào này đã bị thành phố lịch sử người giới""",
    'hi': """ka ki ke hai kaise kya kyu kyun kyon aur mein me se ko itna bana bada kaun tha thi the nahi itihas
        kahani duniya raaz""",
    'az': """və bir bu niyə necə üçün ilə nə çox daha var yox olan oldu həyat dünya tarix şəhər insan yaşayırdı""",
    'fi': """ja on ei se että oli miksi miten mitä kuka missä kun kaupunki historia maailma elämä suomi""",
}
# Letters that appear in one of the supported languages only (or almost only).
LETTERS = {'de': 'äß', 'es': 'ñ¿¡', 'pl': 'ąćęłńśźż', 'pt': 'ãõ', 'fr': 'œêèùûîë', 'tr': 'ğış', 'it': 'ìò',
           'sv': 'å', 'da': 'æø', 'ro': 'țșă', 'cs': 'ěřůčž', 'hu': 'őű', 'vi': 'ạảấầậẩắằặếềệểịỏọốồộổớờợởủụứừựửữđ', 'az': 'ə'}
# Shared letters: weak evidence for each language that uses them.
SHARED = {'de': 'öü', 'tr': 'öüç', 'pt': 'çáâêóúíéà', 'fr': 'çâéàô', 'es': 'áéíóú', 'it': 'èàùé', 'pl': 'ó',
          'sv': 'äö', 'ro': 'âî', 'cs': 'áéíýšú', 'hu': 'áéíóöúü', 'az': 'öüçşğı', 'fi': 'äö'}

_known_words = {code: frozenset((text + ' ' + TOPICAL.get(code, '')).split())
                for code, text in {**STOPWORDS, **OTHERS}.items()}
_weight = {word: 1 / sum(word in words for words in _known_words.values())
           for words in _known_words.values() for word in words}


def _lower(text):
    return text.replace('İ', 'i').lower()


def _signs(title):
    """Signs of every known Latin language in the title: {code: points}."""
    text, possessive = POSSESSIVE.subn(' ', _lower(title))
    words = ANY_WORD.findall(text)
    score = {}
    for code, known in _known_words.items():
        points = sum(_weight[word] for word in words if word in known)
        points += 1.5 * sum(letter in text for letter in LETTERS.get(code, ''))
        points += .3 * sum(letter in text for letter in SHARED.get(code, ''))
        score[code] = points
    score['en'] += .5 * bool(possessive)
    return score


def detect(title):
    """Code of the language a title is written in, or None when the title does not tell.

    May name a language the search does not offer."""
    if CYR.search(title):
        return 'ru'
    if OTHER_SCRIPT.search(title):
        return 'other'
    score = _signs(title)
    first, second = sorted(score.values(), reverse=True)[:2]
    return max(score, key=score.get) if first >= .5 and first > second * 1.2 else None


@dataclass(frozen=True)
class Language:
    code: str
    name: str               # for the screen: «немецкий»
    where: str              # «на немецком»
    country: str
    suggest: tuple          # how viewers of this language continue a topic
    alphabet: str
    linking: frozenset      # words that do not change the meaning of a query

    @property
    def russian(self):
        return self.code == 'ru'

    def owns(self, title, allow_ukrainian=False):
        """Is the title written in this language?"""
        if self.russian:
            return bool(CYR.search(title)) and (allow_ukrainian or not UKR_ONLY.search(title))
        return detect(title) == self.code

    def possible(self, title):
        """The title does not tell its language, but no other language fits it better."""
        if self.russian or detect(title) is not None:
            return False
        score = _signs(title)
        return score[self.code] >= max(score.values())

    def words(self, text):
        return RUSSIAN_WORD.findall(text) if self.russian else ANY_WORD.findall(_lower(text))

    def stems(self, text):
        """Основы значимых слов (первые 5 букв) -- грубо, но не зависит от падежей."""
        return {w.lower()[:5] for w in self.words(text) if len(w) >= 4 and w.lower() not in self.common
                and not w.isdigit()}

    def about(self, query, title):
        """Without AI: does the title hold every word of the query?"""
        wanted = self.stems(query)
        if wanted:
            return wanted <= self.stems(title)
        # «НЛО», «Рим», «UFO»: nothing but short or empty words, so they are looked for as they are, endings aside.
        words = [w.lower() for w in self.words(title)]
        asked = [w.lower() for w in self.words(query)]
        wanted = [w for w in asked if w not in self.common] or asked
        return bool(wanted) and all(any(w.startswith(want) and len(w) <= len(want) + 4 for w in words)
                                    for want in wanted)

    def shares(self, query, title):
        """Has the title at least one telling word of the query?"""
        wanted = self.stems(query)
        return bool(wanted & self.stems(title)) if wanted else self.about(query, title)

    @property
    def common(self):
        return _common[self.code]

    @property
    def seeds(self):
        return SEEDS[self.code]


_common = {'ru': frozenset(RUSSIAN_STOPWORDS.split()),
           **{code: frozenset(text.split()) for code, text in STOPWORDS.items()}}


def _language(code, name, where, country, suggest, alphabet, linking):
    return Language(code, name, where, country, ('{s}', '{s} ', *suggest), alphabet, frozenset(linking.split()))


# Broad topics for a search without the user's own queries.
SEEDS = {
    'ru': (
        'история СССР', 'тайны истории', 'документальный фильм', 'необъяснимые явления', 'криминальные истории',
        'психология отношений', 'биография', 'истории из жизни', 'загадки древних цивилизаций',
        'космос документальный', 'катастрофы расследование', 'реальные истории преступлений', 'как устроено',
        'экономика простым языком', 'военная история', 'жизнь в деревне', 'заброшенные места',
        'мистические истории', 'истории успеха', 'разбор фильма', 'аудиокнига рассказ', 'древний мир',
    ),
    'en': (
        'ancient history mysteries', 'true crime stories', 'unexplained phenomena',
        'psychology of relationships', 'space documentary', 'disaster investigation', 'how it is made',
        'economics explained', 'military history', 'abandoned places', 'survival stories',
        'biography documentary',
    ),
    'de': (
        'rätsel der geschichte', 'wahre verbrechen', 'unerklärliche phänomene', 'psychologie beziehung',
        'weltall doku', 'katastrophen doku', 'wie funktioniert', 'wirtschaft einfach erklärt',
        'militärgeschichte', 'verlassene orte', 'leben in der ddr', 'biografie doku',
    ),
    'es': (
        'misterios de la historia', 'crímenes reales', 'fenómenos inexplicables', 'psicología de pareja',
        'documental del espacio', 'catástrofes documental', 'cómo se hace', 'economía explicada',
        'historia militar', 'lugares abandonados', 'historias de supervivencia', 'biografía documental',
    ),
    'pl': (
        'zagadki historii', 'prawdziwe zbrodnie', 'niewyjaśnione zjawiska', 'psychologia związków',
        'kosmos dokument', 'katastrofy dokument', 'jak to działa', 'ekonomia po ludzku', 'historia wojskowości',
        'opuszczone miejsca', 'życie w prl', 'biografia dokument',
    ),
    'pt': (
        'mistérios da história', 'crimes reais', 'fenômenos inexplicáveis', 'psicologia do relacionamento',
        'documentário espaço', 'desastres documentário', 'como é feito', 'economia explicada',
        'história militar', 'lugares abandonados', 'histórias de sobrevivência', 'biografia documentário',
    ),
    'fr': (
        "mystères de l'histoire", 'affaires criminelles', 'phénomènes inexpliqués', 'psychologie du couple',
        'documentaire espace', 'catastrophes documentaire', 'comment ça marche', 'économie expliquée',
        'histoire militaire', 'lieux abandonnés', 'histoires de survie', 'biographie documentaire',
    ),
    'tr': (
        'tarihin gizemleri', 'gerçek suç hikayeleri', 'açıklanamayan olaylar', 'ilişki psikolojisi',
        'uzay belgeseli', 'felaket belgeseli', 'nasıl yapılır', 'ekonomi anlatımı', 'savaş tarihi',
        'terk edilmiş yerler', 'hayatta kalma hikayeleri', 'biyografi belgesel',
    ),
    'it': (
        'misteri della storia', 'crimini veri', 'fenomeni inspiegabili', 'psicologia di coppia',
        'documentario spazio', 'disastri documentario', 'come funziona', 'economia spiegata', 'storia militare',
        'luoghi abbandonati', 'storie di sopravvivenza', 'biografia documentario',
    ),
}
LATIN = 'abcdefghijklmnopqrstuvwxyz'
LANGUAGES = {language.code: language for language in (
    _language('ru', 'русский', 'на русском', 'RU',
              ('как {s}', 'почему {s}', 'история {s}', 'как делают {s}', 'из чего делают {s}', 'что будет если {s}',
               'почему нельзя {s}', 'кто придумал {s}', '{s} в ссср', 'правда о {s}', 'секреты {s}', 'тайна {s}'),
              'абвгдежзиклмнопрстуфхцчшэюя', 'в во на о об про из с со и к по за у от для до'),
    _language('en', 'английский', 'на английском', 'US',
              ('how {s}', 'why {s}', 'history of {s}', 'what if {s}', 'who invented {s}', 'the truth about {s}',
               'secrets of {s}', 'mystery of {s}', '{s} explained', '{s} documentary', '{s} story'),
              LATIN, 'the a an of in on to and for about with from by at'),
    _language('de', 'немецкий', 'на немецком', 'DE',
              ('wie {s}', 'warum {s}', 'geschichte {s}', 'was wäre wenn {s}', 'wer hat {s} erfunden',
               'die wahrheit über {s}', 'geheimnisse {s}', '{s} einfach erklärt', '{s} doku', '{s} geschichte'),
              LATIN + 'äöü', 'der die das den dem des ein eine und in im von vom zu zum zur mit für über auf am an'),
    _language('es', 'испанский', 'на испанском', 'ES',
              ('cómo {s}', 'por qué {s}', 'historia de {s}', 'qué pasaría si {s}', 'quién inventó {s}',
               'la verdad sobre {s}', 'secretos de {s}', 'misterio de {s}', '{s} explicado', '{s} documental'),
              LATIN + 'ñ', 'el la los las un una de del en y a al para por con sobre'),
    _language('pl', 'польский', 'на польском', 'PL',
              ('jak {s}', 'dlaczego {s}', 'historia {s}', 'co by było gdyby {s}', 'kto wymyślił {s}',
               'prawda o {s}', 'tajemnice {s}', 'sekrety {s}', '{s} dokument', '{s} historia'),
              LATIN + 'łśż', 'w we z ze i na o do od dla za po przez u'),
    _language('pt', 'португальский', 'на португальском', 'BR',
              ('como {s}', 'por que {s}', 'história de {s}', 'e se {s}', 'quem inventou {s}', 'a verdade sobre {s}',
               'segredos de {s}', 'mistério de {s}', '{s} explicado', '{s} documentário'),
              LATIN, 'o a os as um uma de do da dos das em no na nos nas e para por com sobre'),
    _language('fr', 'французский', 'на французском', 'FR',
              ('comment {s}', 'pourquoi {s}', 'histoire de {s}', 'et si {s}', 'qui a inventé {s}',
               'la vérité sur {s}', 'secrets de {s}', 'mystère de {s}', '{s} expliqué', '{s} documentaire'),
              LATIN + 'é', 'le la les un une de des du en et à au aux dans pour par sur avec d l'),
    _language('tr', 'турецкий', 'на турецком', 'TR',
              ('{s} nasıl', '{s} neden', '{s} tarihi', '{s} olsaydı ne olurdu', '{s} kim icat etti',
               '{s} gerçekleri', '{s} sırları', '{s} gizemi', '{s} belgesel', '{s} hikayesi'),
              LATIN + 'çğıöşü', 've ile bir bu da de için'),
    _language('it', 'итальянский', 'на итальянском', 'IT',
              ('come {s}', 'perché {s}', 'storia di {s}', 'cosa succederebbe se {s}', 'chi ha inventato {s}',
               'la verità su {s}', 'segreti di {s}', 'mistero di {s}', '{s} spiegato', '{s} documentario'),
              LATIN, 'il lo la i gli le un una di del della dei delle in nel nella e a al alla per con su da'),
)}
RUSSIAN = LANGUAGES['ru']
