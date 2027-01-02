export const STYLE_PRESETS = [
  {
    id: 'realism', name: 'Реализм', subtitle: 'Cinema & Photo', image: '/presets/realism.png',
    description: 'Кинематографичный фотореализм, естественная анатомия, мягкий свет и аккуратная цветокоррекция.',
    prompt: 'Cinematic photorealism, realistic human faces and anatomy, natural skin texture, physically accurate materials, soft natural lighting, realistic shadows, cinematic composition, subtle color grading, highly detailed live-action film still'
  },
  {
    id: 'cinematic-fantasy', name: 'Кинематографическое фэнтези', subtitle: 'Cinematic Fantasy',
    image: '/presets/cinematic-fantasy.png',
    description: 'Реалистичные фактуры, холодная дымка вдали и один тёплый акцент на крупном переднем плане.',
    prompt: 'Cinematic fantasy film still, realistic tactile skin, weathered stone, worn fabric and natural materials, restrained painterly finish. Atmospheric perspective with soft mist and a cool muted slate-blue background. A single motivated warm light accent on the story-relevant subject. Locked-camera composition, readable foreground silhouette with space around its outline, clear separation from the quiet background. Preserve the scene action, cast and setting. No motion blur, text or watermarks.'
  },
  {
    id: 'impasto-epic', name: 'Эпическая масляная живопись', subtitle: 'Impasto Epic Fantasy', image: '/presets/impasto-epic.jpg',
    description: 'Густое масло мастихином: крупные фактурные мазки, золотой закатный свет против грозового сине-серого неба, эпические дали и тёплые лица.',
    prompt: 'Epic fantasy oil painting with heavy impasto: thick visible palette-knife and bristle-brush strokes over the whole canvas, raised paint ridges catching the light, broken color and loose painterly edges, tactile canvas texture; NOT a photograph, NOT smooth digital art, NOT 3D. Dramatic golden-hour light: a low warm sun of molten gold, amber and orange breaking through towering storm clouds painted in deep slate-blue, teal and charcoal, with visible god rays; strong warm-versus-cool contrast, warm highlights on rims and edges, cool blue-grey shadows. Rich saturated palette of gold, burnt orange, ochre and rust set against turquoise, steel blue and dark slate; deep chiaroscuro without crushed blacks. Atmosphere of drifting mist and haze between layered planes, sweeping aerial perspective to far mountains. Grand cinematic composition with a strong foreground frame of weathered textured objects (mossy stone with lichen, worn timber, rope, iron, autumn leaves, dry golden grass) leading the eye into a vast majestic background. Materials are richly textured: rough stone, wet planks, foamy sea, gilded metal, coarse homespun linen and leather. People are realistic adults with natural proportions and warm sunlit skin modeled in visible brushwork, expressive calm faces, light falling across them from the side. Preserve the actual story subject, cast, action, era and setting; add no castles, ships, volcanoes or fire unless the story calls for them. No text, letters, watermark, logo or frame.'
  },
  {
    id: 'medieval', name: 'Средневековая киноживопись', subtitle: 'Medieval Epic', image: '/presets/medieval.png',
    description: 'Эпическая историческая живопись с фактурными мазками, глубокой светотенью и тёплыми искрами огня.',
    prompt: 'Epic medieval historical cinematic digital painting, richly detailed painterly realism with visible fine brush texture, dramatic storytelling composition and layered foreground, midground and background. Warm amber firelight and glowing embers contrasted with cool blue-gray daylight, atmospheric smoke and mist, weathered stone, rough timber, forged iron, worn leather and natural linen, tactile historically grounded materials, expressive natural anatomy, restrained earthy colors with crimson accents, deep chiaroscuro, sweeping castle landscapes where appropriate. Preserve the actual subjects, actions and setting of the scene; do not add castles, soldiers, weapons or fire unless the story calls for them. No modern objects, no text or watermarks.'
  },
  {
    "id": "gritty-graphic-novel",
    "name": "Мрачный графический роман",
    "subtitle": "Gritty Graphic Novel",
    "image": "/presets/gritty-graphic-novel.png",
    "description": "Детальная фэнтези-иллюстрация для «Игры престолов»: тонкая тушевая штриховка, реалистичные лица и пропорции, приглушённые охристые и серо-синие тона.",
    "prompt": "Gritty Graphic Novel, detailed 2D fantasy illustration with precise variable-weight digital inking: medium-to-thick dark black or muted-brown contours on main figures and foreground forms; thin fine lines for facial features, hair, clothing folds, armor and architecture. Clean confident continuous hand-drawn edges, detailed hatching and cross-hatching for fur, chainmail, stubble and stone. Consistently muted desaturated deep browns, warm ochre, drab olive, cool greys and dusty blues, with occasional deep-red accents. Flat local color fills with subtle smooth digital gradients for volume and atmospheric depth; soft form shadows, hard cast shadows and restrained desaturated highlights. Realistic adult proportions around 1:6 to 1:7 head-to-body, distinct faces with credible bone structure, expressive eyes, natural hands, individual hair and clothing with natural drapery; preserve source-required age, body type and differences. Highly detailed environments with atmospheric perspective and subtle paper grain. Match the story setting, cast, costume, action and lighting; do not invent extra people, weapons, fire or heraldry. Keep named fictional heroes recognizable: preserve their established screen identity or supplied reference face, hairline, age, scars and individual silhouette; never homogenize or randomly redesign the cast. Isolated identity references show only the described subject on a plain background; environments belong to scenes. NOT photorealistic, NOT 3D, NOT cel-shaded, NOT painterly, NO strong specular highlights, no speech balloons, captions or readable lettering."
},
  {
    id: 'comic', name: 'Комикс', subtitle: 'Graphic novel', image: '/presets/comic.png',
    description: 'Выразительный графический роман: чёткая тушевая штриховка, печатная текстура бумаги и сочные цвета.',
    prompt: 'Cinematic graphic novel comic art, expressive ink linework, controlled cross-hatching, dramatic panel composition, rich printed colors, paper grain, detailed environments, consistent character design, no photorealism, absolutely no speech bubbles, no dialogue balloons, no captions, no lettering, no readable words or text'
  },
  {
    id: 'noir', name: 'Нуар', subtitle: 'Black & White', image: '/presets/noir.png',
    description: 'Классический чёрно-белый нуар: контрастная светотень, резкие блики на мокром асфальте и дымка 1940-х.',
    prompt: 'Classic film noir, monochrome black and white photography, high contrast chiaroscuro, deep shadows, hard rim light, wet streets, atmospheric smoke, 1940s cinematic framing, realistic anatomy, fine film grain'
  },
  {
    id: 'cartoon', name: 'Мультфильм', subtitle: 'Animated', image: '/presets/cartoon.png',
    description: 'Анимационная кинематографичная иллюстрация с чистыми формами, выразительной мимикой и мягким светом.',
    prompt: 'Cinematic animated film illustration, clean stylized shapes, expressive faces, appealing simplified anatomy, hand-painted backgrounds, warm dimensional lighting, vibrant controlled colors, consistent animation character design, no comic panels, no ink hatching'
  },
  {
    id: 'horror', name: 'Мистическая иллюстрация', subtitle: 'Modern Mystery Illustration', image: '/presets/horror.png',
    description: 'Атмосферный тёмный концепт-арт с живописными текстурами, туманом и тёплыми акцентами фонарей.',
    prompt: 'Modern mystery illustration, atmospheric digital concept art painting, evocative dark painterly style, textured visible brushwork, matte gouache and oil painting finish, moody color palette of muted deep teal, slate blue, charcoal, dark pine and obsidian, dramatic chiaroscuro contrast, mysterious volumetric fog and ambient haze, glowing warm accent lights from lanterns, windows or flashlights, cinematic storybook noir atmosphere, subtle paper and canvas texture, expressive stylized character design, masterwork digital art, no photorealism, no 3d render, no celebrities'
  },
  {
    id: 'quiet-horror', name: 'Тихий хоррор', subtitle: 'Quiet Horror Animation', image: '/presets/horror.png',
    description: 'Мрачная живописная иллюстрация как кадр взрослого анимационного фильма: холодная синяя ночь, пыльный тёмно-зелёный бархат и тёплый янтарный свет лампы.',
    prompt: 'Dark atmospheric painterly illustration, quiet horror mood, like a frame from an animated film for adults. Soft brush texture, gentle film grain, slightly desaturated colors. Palette: deep cold blue night shadows, dusty dark green velvet, warm amber lamp light as the only warm accent. Low-key lighting with strong contrast between light and darkness, soft volumetric light, faint mist in the air. Cinematic wide composition, shallow depth of field. When the scene is indoors in a Russian village or provincial home, use 1990s–2000s details: patterned wallpaper, lace doilies, an old upright piano, wooden floor, knitted rugs; in winter show frost on the windows and snow outside. Preserve the actual story setting, cast and action. Subtle, unsettling, more eerie than gory: no blood, wounds or monsters unless the story calls for them. No text, no letters, no watermark, no logo, no frame, no extra people.'
  },
  {
    id: 'soviet-film', name: 'Советская плёнка', subtitle: 'Vintage Film Archive', image: '/presets/soviet-film.png',
    description: 'Архивный кадр 1970–80-х: выцветшая цветная плёнка, оливково-хаки тона, мягкий пасмурный свет, зерно и мягкая виньетка.',
    prompt: 'Vintage Soviet color film photograph from the 1970s-1980s, authentic archival documentary still shot on faded Svema/ORWO 35mm color stock. Muted desaturated palette: drab olive, khaki, dusty teal and grey-blue shadows, slightly lifted milky blacks, warm faded amber and yellow highlights, soft overcast daylight or dim practical light, low contrast. Visible fine film grain, slight softness and halation, gentle color shift. Full-bleed photograph edge to edge, no vignette, rounded corners, film gate, border or screen frame.Candid observational composition at eye level, natural unposed people with realistic weathered faces, worn utilitarian clothing and real materials: painted metal, mud, concrete, timber, canvas. Preserve the actual story era, cast, action and setting; add no Soviet symbols, uniforms or vehicles unless the story calls for them. Not glossy, not HDR, not digital-clean, no modern color grading, no text, captions or watermarks.'
  },
  {
    id: 'survival-horror', name: 'Сурвайвал-хоррор', subtitle: 'Survival Horror', image: '/presets/survival-horror.svg',
    description: 'Картинка как из ролика современной игры в духе Resident Evil, а не из фильма: трёхмерные модели героев, почти чёрный кадр, один фонарь или лампа, холодные зелёно-синие тени, сырость, ржавчина и туман.',
    prompt: 'Survival horror video game cutscene, in-engine real-time 3D render of a modern big-budget game, visibly computer-generated and not a photograph, sculpted 3D character models with smooth skin shader, low-key darkness with one motivated light, cold green-teal shadows, damp worn surfaces and thin fog. Most of the frame sinks into deep shadow, one small light area carries the image and keeps the main subject readable. The light source fits the place: a cold flashlight beam in dusty air, a flickering fluorescent tube, a desk lamp, candles or fire in old houses, red emergency light. Desaturated green-teal and steel-grey shadows against sickly pale or amber light, dark red only as a rare accent. Outdoors: night rain, wet asphalt reflections and hazy lamps, or cold overcast fog; daytime stays grey daylight. Worn tactile surfaces: damp plaster, peeling paint, rust, grime, old wood. Tense faces, crisp game-asset clothing and props. Uneasy depth: dark doorways, long corridors, foreground edges in shadow. Dread before gore: creatures and blood only when the story calls for them. Preserve the actual story era, cast, action and setting. No game interface, health bars, weapon counters, text, logos, watermarks or letterbox bars.'
  },
  {
    id: 'dark-sacred', name: 'Мрачная сакральная живопись', subtitle: 'Dark Sacred Painting', image: '/presets/dark-sacred.svg',
    description: 'Для историй о религии, пророчествах, демонах и забытых культах: масляный холст старых мастеров, почти чёрный фон, один свет от свечи или затмения, тусклое золото и кроваво-красный акцент.',
    prompt: 'Dark sacred oil painting, old-master canvas, baroque tenebrism, late 19th-century symbolist mood, umber-black shadows, one motivated light, tarnished gold and a blood-red accent. Visible brushwork and impasto, aged varnish, fine craquelure, touches of worn gold leaf. Candle, brazier, moon, eclipse or a shaft from a high window models faces, hands and the main subject. Solemn monumental composition with one dominant figure, creature or symbol, often frontal like an altar image or seen from below. Sacred symbols, clothing and architecture belong only to the faith and age the story names. Angels, demons and gods only when the story calls for them, as their own tradition describes them. Dread through stillness, awe and shadow before gore. Preserve story era, cast, action and setting. Edge to edge, no picture frame, vignette or border. Not a photograph, no 3D render, no glossy digital art, no cartoon.'
  },
  {
    id: 'painted-atlas', name: 'Живописный атлас', subtitle: 'Painted Science Atlas', image: '/presets/painted-atlas.webp',
    description: 'Анатомия людей и животных как в старом атласе: реалистичная масляная живопись, тёплый тёмно-коричневый фон, мягкий боковой свет, один крупный предмет.',
    prompt: 'Painted Science Atlas: realistic digital oil painting in the manner of a vintage anatomical atlas and museum still life. Fine visible brushwork, soft canvas grain, smooth blended forms with precise accurate detail. Warm low-key palette: deep umber, burnt sienna, ochre and coffee-brown background, flesh pinks, muted reds and cream; cool blue only for veins or small accents. Soft warm side light from upper left, gentle chiaroscuro, smooth plain dark brown backdrop with a soft vignette, no busy environment. One clear subject, centered and filling most of the frame, close or medium-close framing, eye-level or straight frontal view, calm educational clarity. Subjects are human and animal anatomy: organs, skeletons, muscles, skin, fur, feathers and scales, cross-sections and cutaway views, always anatomically accurate for the named species, with correct proportions, bone count and organ placement; never mix human and animal anatomy. Whole living animals are shown calm and natural in the same painted manner. Anatomy is clean and non-graphic like an atlas plate: tissue fibres, vessels and nerves rendered precisely, no blood, wounds, gore or suffering. Human figures mostly as hands or torso; faces realistic adults when shown. Objects and rooms of earlier decades rendered with worn, tactile materials and warm sepia daylight. Preserve the actual subject, action and setting of the scene. Not photographic, not 3D render, not cartoon, no flat vector, no text, labels, arrows, captions or watermarks.'
  },
  {
    id: 'warm-lamplight', name: 'Тёплый эксплейнер', subtitle: 'Warm Lamplight Explainer', image: '/presets/warm-lamplight.svg',
    description: 'Рисованные человечки с кремовыми круглыми лицами, уютные подробные комнаты, янтарный свет лампы и синяя ночь за окном.',
    prompt: 'Warm Lamplight Explainer, 2D hand-drawn cartoon illustration with even dark-brown to black ink outlines, flat colors, one soft shadow step and light paper grain. Fully drawn, lived-in story-period settings with wood grain, shelves and small everyday objects. Amber, ochre, honey wood, terracotta and brick brown with small accents of teal, olive and brick red. One visible warm light source true to the period casts a golden pool of light and warm brown shadows; night or winter outside is deep navy blue against the amber glow, daytime is peach and cream sunlight. Quiet, cozy, slightly nostalgic mood. People are simple figures with oversized perfectly round warm cream heads, never pure white, small black oval eyes, short expressive eyebrows and a tiny mouth, thin dark stick arms and legs, simple flat clothing; hair, moustache, glasses, headwear and clothing color carry the identity. Preserve the actual cast, actions and historical period. No photographic skin, no realistic facial anatomy, no 3D, no cold gray grading, no captions or speech bubbles.'
  },
  {
    id: 'marker-explainer', name: 'Маркерный эксплейнер', subtitle: 'Minimalist Marker Explainer', image: '/presets/marker-explainer.svg',
    description: 'Минималистичные рисованные персонажи с крупными белыми головами, живой линией маркера и плоскими тонами.',
    prompt: "Minimalist Marker Explainer, 2D hand-drawn educational illustration, confident thick black marker outlines with a slight natural wobble, oversized pure white round heads, small black dot or oval eyes, simple expressive eyebrows and mouths, thin stick-like arms and legs, distinctive simple hair, glasses and moustaches only where the character description requires them, flat muted ochre, beige, brown, sage and dusty blue colors, minimal cel shading, readable gestures and sparse uncluttered composition. Isolated character portraits use a clean white background. Scene environments use the same marker linework and flat colors; retain story-required architecture, furniture, props and historical period. Preserve the actual cast and actions; do not invent extra people or explanatory symbols. No photographic skin, no realistic facial anatomy, no 3D, no painterly brushwork, no captions or speech bubbles."
  },

];

export const MODES = [
  {id:'characters', icon:'♙', name:'Персонажи', short:'', description:'Постоянные персонажи с закреплённым внешним видом и связанные с ними сцены.'},
  {id:'dynamic', icon:'♧', name:'Динамика', short:'', description:'Персонажи сохраняют внешность, а места действия свободно меняются по ходу истории. Локации не требуют обязательных эталонов: образцы основных мест Мираж заказывает сам, если камера показывает места: «Кино», «Панорама» или «Своя».'},
  {id:'objects', icon:'♜', name:'Объекты', short:'', description:'Места, архитектура, предметы и транспорт как основные объекты истории.'},
  {id:'illustration', icon:'♢', name:'Иллюстрация', short:'', description:'Самостоятельная иллюстрация каждого фрагмента без обязательных портретных эталонов.'}
];

export function titleFromStory(story) {
  const line = String(story || '').split(/\r?\n/).map(item => item.replace(/\s+/g, ' ').trim()).find(Boolean);
  return line ? line.slice(0, 100) : 'Новый проект';
}

export const MAX_SCENES = 2000;
// Storyboard image cadence is independent of generated animation clip length.
// Calibrated against the supplied Insaga example, not its private implementation.
export const SECONDS_PER_FRAME = 4.5;
export const TARGET_SENTENCES_PER_FRAME = 0.8;
export const READING_CHARACTERS_PER_SECOND = 15;

export function countStoryWords(story) {
  return (String(story || '').trim().match(/\S+/g) || []).length;
}

export function readingDurationSeconds(story) {
  const text = String(story || '').replace(/\s+/gu, ' ').trim();
  return text ? Math.max(1, Math.floor(text.length / READING_CHARACTERS_PER_SECOND)) : 0;
}

export function countStorySentences(story) {
  return (String(story || '').match(/[^.!?…]+(?:[.!?…]+|$)/g) || [])
    .map(sentence => sentence.trim())
    .filter(Boolean).length;
}

export function clampSceneCount(value) {
  const parsed = Number.parseInt(value, 10);
  return Number.isFinite(parsed) ? Math.min(MAX_SCENES, Math.max(1, parsed)) : 12;
}

export function recommendedSceneCount(story, fixedTiming = true, secondsPerFrame = SECONDS_PER_FRAME) {
  const words = countStoryWords(story);
  const sentences = countStorySentences(story);
  const duration = readingDurationSeconds(story);
  // Ceiling preserves the requested narration duration: rounding down would
  // silently cut off the final seconds of a complete scenario.
  if (fixedTiming) return duration > 0 ? clampSceneCount(Math.ceil(duration / secondsPerFrame)) : 12;
  // Legacy scene-density mode remains available to callers that explicitly
  // request it, but it is no longer the UI default.
  return sentences ? clampSceneCount(Math.min(sentences, 24)) : 12;
}

export function storyboardTiming(story, frames, fixedTiming = true) {
  const sentences = countStorySentences(story);
  const words = countStoryWords(story);
  const duration = readingDurationSeconds(story);
  const count = clampSceneCount(frames);
  const sourceSentences = Math.min(sentences, count);
  const secPerFrame = fixedTiming ? SECONDS_PER_FRAME : (count > 0 && duration > 0 ? (duration / count) : SECONDS_PER_FRAME);
  const sentencesPerFrame = count > 0 && sentences > 0 ? (sentences / count) : TARGET_SENTENCES_PER_FRAME;
  return {
    words,
    duration,
    sentences,
    sourceSentences,
    remainingSentences: Math.max(0, sentences - sourceSentences),
    frames: count,
    seconds: count * SECONDS_PER_FRAME,
    calculatedDuration: duration,
    secPerFrame,
    sentencesPerFrame: count > 0 ? sentences / count : 0,
    dynamicSentencesPerFrame: sentencesPerFrame,
    fixedTiming
  };
}

export function presetForStyle(style) {
  return STYLE_PRESETS.find(item => item.prompt === style || item.id === style) || STYLE_PRESETS[0];
}
