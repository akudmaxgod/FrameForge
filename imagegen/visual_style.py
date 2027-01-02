"""Rendering contract for the channel's explicitly selected stick-figure preset."""
MARKER_PREFIX = 'Minimalist Marker Explainer'
MARKER_GRAPHICS = (
    '2D marker line illustration, thick black outlines in ink with gentle hand-drawn wobble, rounded ends and varied pressure, '
    'flat muted earth colors: warm beige, charcoal, gray and subdued brown. '
    'Restrained soft shading in the environment only; readable illustrated rooms and props with simple perspective. '
    'No photographic rendering, 3D, glossy surfaces, comic-book anatomy or painterly brushwork.')
MARKER_FIGURES = (
    'Only the declared visible people are STICK FIGURES: oversized white round heads with a clean circular black contour, '
    'large round heads and simplified bodies; flexible proportions follow the pose and shot. Bare distant limbs may be thin strokes, while sleeves and trousers have simple flat volume. Close-up arms and hands may have outlined volume and a few finger lines when the action needs them. '
    'The head is a white circle, not a white-painted anatomically shaped human face. '
    'Avoid photographic skin and detailed muscle modeling; preserve source-required body shape, visible illness and hand actions. '
    'SHOT-SCALE RULE: in close-ups and medium shots, show the reference identity using flat-color hairstyle, moustache, glasses, '
    'simple oval eyes, expressive eyebrows and mouth; small nose, ears, age lines or illness markings may appear where identity or the scene requires them. Keep the simplified drawn proportions. '
    'In wide, long and establishing shots, use mainly plain white circular heads with minimal detail; retain visible illness cues needed for the story even in a wide view; '
    'preserve identity through clothing, silhouette, position and action. '
    'Do not paste detailed reference faces onto small distant heads. Reference images define identity, not realistic anatomy or rendering style. '
    'Never invent extra figures.')
MARKER_WIRE = (
    '2D marker illustration, black hand-drawn outlines, muted beige/gray/brown setting. '
    'Declared people only: STICK FIGURES with large white round heads and simple clothed bodies. Thin bare limbs at distance; sleeves/trousers may have volume, close-up hands may have fingers. Bold gently wobbly ink; no realistic anatomy or glossy vector finish. '
    'Close/medium shots: simple reference features, expressive face and source-required age/illness marks. '
    'Wide/long/establishing shots: mostly plain white heads; identity by clothing/action, but retain story-required visible symptoms. '
    'References supply identity, not rendering style. No photo/3D.')

MEDICAL_STORY = 'Medical story visibility: when the CURRENT scene source explicitly describes illness, pain or a visible physical sign, make that fact readable through the specified body region, pose, expression or appearance. Preserve explicitly stated swelling, asymmetry, pallor, wasting, skin changes or restricted movement; the simplified style must not erase them. Use only signs and symptom actions supported by the current source, never infer new signs from a diagnosis alone, invent injury/blood, or carry a previous illness into a recovered scene. For internal or non-visible illness use the source-described behavior/expression; do not invent a cutaway, medical diagram or new anatomical finding.'
MARKER_WIRE += " " + MEDICAL_STORY

# The same drawn figures with warm cream faces, furnished rooms and lamplight.
WARM_PREFIX = 'Warm Lamplight Explainer'
WARM_GRAPHICS = (
    '2D hand-drawn cartoon illustration, even dark-brown to black ink outlines of medium weight on every figure and object, '
    'flat colors with one soft shadow step and a gentle light gradient, light paper grain. '
    'Fully drawn, lived-in setting from wall to wall: wood grain, shelves, tools, dishes, cloth and other small period-true objects of this story, in clear simple perspective. '
    'Palette: amber, ochre, honey wood, terracotta and brick brown with small accents of teal, olive and brick red. '
    'LIGHT: warm and true to the period, soft brown shadows. Time of day and weather come from the source: daytime is peach and cream sunlight; '
    'at night a lamp or fire makes a golden pool of light and the outside is deep navy. Quiet, cozy, slightly nostalgic mood. '
    'No photographic rendering, 3D, glossy vector finish, neon, cold gray grading or empty white background.')
# "Oversized head, small body" alone made Flow draw stout barrel figures.
WARM_BUILD = (
    'BUILD: slim, light figures about three heads tall; the round head is one third of full height and as wide as the shoulders. '
    'Narrow sloping shoulders, slim straight torso, thin sleeves, tiny hands, two thin black stick legs below the hem. '
    'Never stout, chubby, barrel-shaped, bulky or thick-limbed unless the identity states a heavy build. ')
# Naming a queue, staff or night here put them into every single frame.
WARM_FRAMING = (
    'FRAMING: follow the CAMERA of this frame. A wide or medium shot shows whole slim figures and their surroundings; '
    'a close-up shows hands, one object or one face no taller than half the frame. '
    'If the narrated line is abstract, show one telling object, a detail or a simple visual metaphor from this story instead of the general room again. ')
# Without this anybody outside the cast came out as an ordinary cartoon person.
WARM_EVERYONE = (
    'Any person in the picture, named or not, near or far, has the SAME simple round-headed design. '
    'No ears, no drawn noses, no realistic faces or adult anatomy on anyone. '
    'Draw only the people this moment needs, no invented bystanders. ')
WARM_FIGURES = (
    WARM_EVERYONE +
    'Design: perfectly round smooth head, flat WARM CREAM (ivory-beige, about #F6E7C8), '
    'never pure white, gray or pink realistic skin; hands and bare skin use the same warm cream. In lamplight the face takes a soft golden tint. '
    'Small solid black oval eyes, thin expressive eyebrows, a tiny simple mouth, no nose or a minimal one. '
    'Hair is absent or ONE FLAT SOLID SHAPE with a clean edge: never drawn curls, strands or texture, even when a reference shows them. '
    + WARM_BUILD +
    'Plain flat unpadded clothing, small simple cream hands; no large white cartoon gloves. '
    'Named people wear exactly the clothes, colors, hair and headwear of their reference. Everyone else is bald and wears muted gray-brown or olive, so that the named people stand out. '
    'Identity is carried by hair shape, moustache, beard, glasses, headwear and clothing color: keep them the same as the reference in every shot. '
    'STAGING: make the source action readable without text through pose, hands and the object used, not a character merely standing and staring. '
    + WARM_FRAMING +
    'Foreground objects of the place partly frame the view. '
    'Objects have ordinary real-life size and are recognizable at once. '
    'Emotion is restrained and shown by eyebrows, head tilt and posture. Distant figures keep the round cream head and clothing color with fewer details. '
    'Preserve source-required age, body shape, visible illness and hand actions. Never invent extra figures.')
WARM_WIRE = (
    '2D hand-drawn cartoon, even dark ink outlines, flat colors, soft shading, paper grain; world of amber, ochre, honey wood and brown with teal, olive and brick-red accents. '
    'Warm period-true light, soft brown shadows. Time of day and weather come from the source: daytime is peach sunlight, at night a golden pool of light and deep navy outside. '
    'Any person has the SAME design: perfectly round smooth WARM CREAM head (#F6E7C8, never white), black oval eyes, thin eyebrows, tiny mouth; no ears, nose or realistic face. '
    'BUILD: slim, about three heads tall; narrow sloping shoulders, slim torso, thin sleeves, tiny hands, thin black stick legs. Never stout, chubby or bulky unless identity states it. '
    'Named people keep the exact clothes, colors, hair, glasses and headwear of their reference; everyone else is bald in muted gray-brown or olive. '
    'Draw only the people this moment needs. Follow the CAMERA: a close-up shows hands, one object or one face within half the frame. '
    'If the line is abstract, show one telling object, detail or simple visual metaphor from this story, not the general room again. No photo/3D. '
    'Show illness, pain or injury exactly as the current source states it; never infer, invent or carry over signs.')
WARM_PORTRAIT = (
    'Style: Warm Lamplight Explainer. 2D cartoon figure, even dark ink outline. The head is a large perfect circle, as wide as the shoulders: no ears, no chin, no neck line, never egg-shaped. Hands are empty. '
    'Head, hands and bare skin are flat WARM CREAM (ivory-beige, about #F6E7C8), clearly warmer and darker than the white background, never pure white. '
    'Small solid black oval eyes, thin expressive eyebrows, tiny mouth; no nose or a minimal one; age lines or illness markings only where identity requires them. '
    'Hair, if any, is one flat solid shape with a clean edge: no curls, strands or texture. '
    + WARM_BUILD +
    'Plain flat unpadded clothing in one clear color: brick red, olive, teal, burgundy or slate blue; mustard or ochre only if Identity data states it. '
    'Eyewear, headwear and facial hair only if Identity data states them. '
    'One soft shadow step; no realistic skin, 3D or glossy vector finish. ')


def is_warm_style(style):
    return str(style or '').strip().casefold().startswith(WARM_PREFIX.casefold())

def is_marker_style(style):
    """Drawn round-headed figures: both presets share portraits rules and reviews."""
    return is_warm_style(style) or str(style or '').strip().casefold().startswith(MARKER_PREFIX.casefold())

def marker_wire(style):
    return WARM_WIRE if is_warm_style(style) else MARKER_WIRE

def marker_contract(people=True, style=''):
    if is_warm_style(style):
        return WARM_GRAPHICS + (' ' + WARM_FIGURES + ' ' + MEDICAL_STORY if people
                                else ' Draw only the required setting and objects; no people or body parts.')
    return MARKER_GRAPHICS + (' ' + MARKER_FIGURES + ' ' + MEDICAL_STORY if people else ' Draw only the required setting and objects; no people or body parts.')


GRITTY_PREFIX = "Gritty Graphic Novel"
GRITTY_INK_STYLE = 'Gritty Graphic Novel: visibly hand-drawn 2D ink illustration across the entire image, including faces and background; clearly visible ink contours and matte flat color shapes, clean variable-weight dark contours, fine facial and architectural lines, hatching for fur/chainmail/stone; muted ochre, brown, olive, slate and dusty blue with sparse deep red. Flat local colors with subtle smooth volume gradients, soft form shadows and hard cast shadows; restrained matte highlights, paper grain, atmospheric depth.'
GRITTY_FLOW_STYLE = GRITTY_INK_STYLE + ' Realistic 1:6-1:7 adult proportions, distinct expressive faces, natural hands and fabric drapery; preserve required age/body differences. Keep each named hero recognizable from their established screen identity or supplied reference, including individual facial structure, hairline, age and scars. Depict only story-required cast, action and setting. No photography, photographic skin, live-action film still, 3D, painterly brushwork, cel shading, glossy highlights, captions or speech balloons.'

def is_gritty_style(style):
    return str(style or "").strip().casefold().startswith(GRITTY_PREFIX.casefold())


FILM_PREFIX = 'Vintage Soviet color film photograph'
FILM_FLOW_STYLE = (
    'Vintage Soviet color film photograph, 1970s-1980s archival documentary still on faded Svema/ORWO 35mm stock: '
    'muted drab olive, khaki, dusty teal and grey-blue shadows, milky lifted blacks, faded warm amber highlights, '
    'soft overcast or dim practical light, low contrast, fine film grain, slight softness and halation. Full-bleed photograph edge to edge: no vignette, rounded corners, film gate, border or screen frame. '
    'Candid eye-level observational framing, natural unposed people with weathered faces, worn real materials. '
    'Keep the story era, cast, action and setting; add no Soviet symbols, uniforms or vehicles unless the story calls for them. '
    'Not glossy, HDR or digital-clean; no modern grading.')
FILM_GROUNDING = 'Photographic, true to the chosen vintage film stock and grain, archival film still.'


def is_film_style(style):
    return str(style or '').strip().casefold().startswith(FILM_PREFIX.casefold())


# A picture from a game, not from a film. Measured on modern survival-horror games: the average brightness is about a tenth of white, one small
# lit area carries the frame, colors are at a third of full saturation.
SURVIVAL_PREFIX = 'Survival horror video game cutscene'
# Projects made before the look became a game picture keep this beginning in their saved style text.
SURVIVAL_FORMER = 'Photoreal survival horror film still'
SURVIVAL_FLOW_STYLE = (
    'Survival horror video game cutscene, in-engine real-time 3D render of a modern big-budget game. Everything is visibly computer-generated, not a photograph and not live action: '
    'sculpted 3D character models with clean game-model faces, smooth skin shader, strand-card hair, slightly idealized features; crisp game-asset props and texture maps, '
    'screen-space reflections, volumetric light, real-time shadows. Portrait references tell who the person is; render them as such a 3D game model too. '
    'Low-key: most of the frame sinks into deep shadow, one small motivated light carries the image and keeps the main subject readable. Its source fits the place: a cold flashlight beam in dusty air, '
    'a flickering fluorescent tube, a desk lamp, candles or fire in old houses, red emergency light. '
    'Desaturated green-teal and steel-grey shadows against sickly pale or amber light; dark red only as a rare accent. '
    'Outdoors: night rain, wet asphalt reflections and hazy lamps, or cold overcast fog; daytime stays grey daylight. '
    'Worn surfaces: damp plaster, peeling paint, rust, old wood. '
    'Uneasy depth: dark doorways, long corridors, light fog. '
    'Dread before gore: creatures and blood only when the story calls for them. '
    'Keep the story era, cast, action and setting. No game interface, health bars, weapon counters, logos or letterbox bars.')
SURVIVAL_GROUNDING = 'In-engine 3D video game render, visibly CG and not a photo, one motivated light, deep readable shadows.'
# A face lost in the dark cannot be matched in the frames: the portrait keeps the world but lights the person.
SURVIVAL_PORTRAIT = (
    'Survival horror video game character model, in-engine real-time 3D render of a modern big-budget game, visibly computer-generated and not a photograph: '
    'sculpted face, smooth skin shader, strand-card hair, tired tense look, worn clothing. '
    'Soft cool key light shows the whole face and hair clearly, gentle teal-grey shadows, desaturated colors, no blood or wounds')

# The hero of a game is recognised by the name; the design comes from the game, never from an actor who played the part.
SURVIVAL_HERO = (
    'Character name: {name}. If this name or the description belongs to an established video game hero, keep that hero instantly recognizable: the in-game character design '
    'with its own facial structure, eyes, nose, hairline, hairstyle, build, age and signature outfit, rendered exactly like the character model of the newest game. '
    'Do not redesign a known hero or replace them with a generic attractive face; clothing and age stated in the description come first. '
    'Never copy an actor from a film or series adaptation, or any real celebrity. If the name is original or unknown, follow only the description. ')


def is_survival_style(style):
    return str(style or '').strip().casefold().startswith((SURVIVAL_PREFIX.casefold(), SURVIVAL_FORMER.casefold()))


# Pictures of places and things: words about faces and people would bring people in.
SURVIVAL_THING = (
    'Survival horror video game environment art, in-engine real-time 3D render of a modern big-budget game, visibly computer-generated and not a photograph: '
    'crisp game-asset props and texture maps, volumetric light, deep readable shadows, one small motivated light, desaturated green-teal and steel-grey tones, '
    'damp plaster, peeling paint, rust and old wood, light fog. No game interface')


# Stories about religions, prophecies, demons and lost cults. Watched channels mix old canvases, frescoes and engravings;
# one story needs one hand, so it is a single painter here. The darkness comes from the light, not from a border.
SACRED_PREFIX = 'Dark sacred oil painting'
SACRED_FLOW_STYLE = (
    'Dark sacred oil painting, an old-master canvas with baroque tenebrism and the uneasy mood of late 19th-century symbolism. '
    'Visible brushwork and impasto, aged varnish, fine craquelure, touches of worn gold leaf. '
    'Most of the frame sinks into umber-black; one motivated light, such as a candle, brazier, moon, eclipse or a shaft from a high window, models faces, hands and the main subject so they read at a glance. '
    'Palette: near-black, burnt umber, bone and tarnished gold with one accent of blood red or ember orange. '
    'Solemn monumental composition: one dominant figure, creature or symbol, often frontal like an altar image or seen from below; small people give scale. '
    'Sacred symbols, clothing and architecture belong only to the faith and age the story names, never mixed. '
    'Angels, demons and gods appear only when the story calls for them and look as their own tradition describes them, painted with the same brush, not like game or comic creatures. '
    'Dread through stillness, awe and shadow before gore. Keep the story era, cast, action and setting. '
    'The painting fills the image edge to edge: no picture frame, museum wall, vignette, film border or torn paper. Not a photograph, 3D render, glossy digital art or cartoon.')
SACRED_GROUNDING = 'The whole image is one dark old-master oil painting on canvas: visible brushwork, aged varnish, one motivated light.'
# The face is what every later frame copies, so the portrait is lit better than the frames.
SACRED_PORTRAIT = (
    'Dark sacred oil painting, old-master portrait on canvas with visible brushwork, aged varnish and fine craquelure. '
    'Plain umber-dark background, soft warm light from one side; the whole face, both eyes, hair and clothes stay clearly readable. '
    'Palette of burnt umber, bone and tarnished gold. No halo, wings or sacred signs unless the description names them. '
    'No picture frame, no text, not a photograph, 3D render or cartoon')
# Pictures of places and things: words about faces and people would bring people in.
SACRED_THING = (
    'Dark sacred oil painting, old-master canvas with visible brushwork, aged varnish and fine craquelure: umber-black shadows, one motivated candle, moon or window light, '
    'burnt umber, bone and tarnished gold with a rare blood-red accent, worn stone, old wood, wax and smoke. No picture frame, not a photograph or 3D render')


def is_sacred_style(style):
    return str(style or '').strip().casefold().startswith(SACRED_PREFIX.casefold())


def portrait_look(style):
    """The style for a portrait: its face must stay readable also in a dark look."""
    return SURVIVAL_PORTRAIT if is_survival_style(style) else SACRED_PORTRAIT if is_sacred_style(style) else style


def fresh_look(style):
    """The style for a place or a thing; an older project has the former words saved."""
    return SURVIVAL_THING if is_survival_style(style) else SACRED_THING if is_sacred_style(style) else style


def photo_look(style):
    """Wire text and closing line of a style with a look of its own, or None."""
    if is_film_style(style):
        return FILM_FLOW_STYLE, FILM_GROUNDING
    if is_survival_style(style):
        return SURVIVAL_FLOW_STYLE, SURVIVAL_GROUNDING
    if is_sacred_style(style):
        return SACRED_FLOW_STYLE, SACRED_GROUNDING
    return None
