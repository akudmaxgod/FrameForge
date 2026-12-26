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
    'LIGHT: one visible warm source true to the period (lamp, bulb, candle, hearth or low sun) spreads a golden pool over the scene, corners fall into warm brown shadow. '
    'Night or winter outside is deep navy and blue with a few small stars, contrasted with the amber glow of a window or open door; daytime is peach and cream sunlight. '
    'Follow the time of day and weather of the source. Quiet, cozy, slightly nostalgic mood. '
    'No photographic rendering, 3D, glossy vector finish, neon, cold gray grading or empty white background.')
# "Oversized head, small body" alone made Flow draw stout barrel figures.
WARM_BUILD = (
    'BUILD: slim, light figures about three heads tall; the head is one third of full height. '
    'Narrow sloping shoulders no wider than the head, slim straight torso, thin sleeves, tiny hands. '
    'Two thin black stick legs, clearly visible below the hem. '
    'Never stout, chubby, barrel-shaped, bulky or thick-limbed unless the identity states a heavy build. ')
WARM_FRAMING = (
    'FRAMING: whole slim figures, about half to two thirds of the frame height, with the room visible around and above them. '
    'Read a medium shot as the whole figure or knees up, a close-up as waist up; a head never fills more than a third of the frame height. ')
# Without this the queue, the staff and passers-by came out as ordinary cartoon people.
WARM_EVERYONE = (
    'EVERY person in the picture, named or not, near or far, including crowd, queue, staff and people seen from behind, '
    'has the SAME simple round-headed design. No ears, no drawn noses, no realistic faces or adult anatomy on anyone. ')
WARM_FIGURES = (
    WARM_EVERYONE +
    'Design: perfectly round smooth head, flat WARM CREAM (ivory-beige, about #F6E7C8), '
    'never pure white, gray or pink realistic skin; hands and bare skin use the same warm cream. In lamplight the face takes a soft golden tint. '
    'Small solid black oval eyes, thin expressive eyebrows, a tiny simple mouth, no nose or a minimal one. '
    'Hair is absent or ONE FLAT SOLID SHAPE with a clean edge: never drawn curls, strands or texture, even when a reference shows them. '
    + WARM_BUILD +
    'Plain flat unpadded clothing, small simple cream hands; no large white cartoon gloves. '
    'Named people wear exactly the clothes, colors, hair and headwear of their reference. Only people without a reference get other plain clothes: brick red, olive, teal, burgundy or slate blue, never mustard. '
    'Identity is carried by hair shape, moustache, beard, glasses, headwear and clothing color: keep them the same as the reference in every shot. '
    'STAGING: make the source action readable without text through pose, hands and the object used, not a character merely standing and staring. '
    + WARM_FRAMING +
    'Foreground objects of the place partly frame the view. '
    'Objects have ordinary real-life size and are recognizable at once. '
    'Emotion is restrained and shown by eyebrows, head tilt and posture. Distant figures keep the round cream head and clothing color with fewer details. '
    'Preserve source-required age, body shape, visible illness and hand actions. Never invent extra figures.')
WARM_WIRE = (
    '2D hand-drawn cartoon, even dark ink outlines, flat colors, soft shading, paper grain. '
    'Detailed story-period setting in amber, ochre, honey wood, brown; foreground objects partly frame the view. '
    'One visible warm period-true light, golden pool, brown shadows; night or winter outside deep navy blue, day peach sunlight. '
    'EVERY person, named or not, including crowd, queue and staff, has the SAME design: round smooth WARM CREAM head (#F6E7C8, never white), black oval eyes, thin eyebrows, tiny mouth; no ears, noses or realistic faces on anyone. '
    'BUILD: slim, about three heads tall; narrow sloping shoulders no wider than the head, slim torso, thin sleeves, tiny hands, thin black stick legs visible below the hem. Never stout, chubby or bulky unless identity states it. '
    'FRAMING: whole figures, half to two thirds of frame height, room around them. Read a medium shot as the whole figure, a close-up as waist up. '
    'Hair absent or one flat shape, no curls. Named people keep exactly the clothes, colors, hair, glasses and headwear of their reference, not its body shape. '
    'Only people without a reference wear plain olive, teal, brick red or burgundy. '
    'Action clear from pose, hands and object. No photo/3D. '
    'Show illness, pain or injury exactly as the current source states it, even in wide shots; never infer, invent or carry over signs.')
WARM_PORTRAIT = (
    'Style: Warm Lamplight Explainer. 2D cartoon figure, perfectly round smooth head, even dark ink outline. '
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
