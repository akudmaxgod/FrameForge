"""Pack our own repeated transport prose; retain source/editorial constraints.

Flow SDK rejected >4000 JS characters synchronously in controlled requests.
The full audit contract remains in snapshots. Nothing user-authored is sliced.
"""
import json,re
from .visual_style import GRITTY_FLOW_STYLE, MARKER_WIRE, MEDICAL_STORY, SACRED_FLOW_STYLE, SURVIVAL_FLOW_STYLE, WARM_PREFIX, WARM_WIRE, marker_contract
from .domain import SOURCE_PEOPLE_UNSPECIFIED

PROVIDER_LIMIT=4000
READY_BUDGET=3850  # the text itself may grow this far: the bridge adds at most one line of 130 characters
BASE_BUDGET=3600  # reserve composite-reference names and one retry instruction
MEDICAL_COMPACT=('Preserve source-stated illness, pain, swelling, asymmetry, pallor, wasting, skin changes and restricted movement in the specified body region, pose or expression, even in wide shots. '
 'Use only signs/actions stated in this CURRENT source; infer no sign from diagnosis alone, add no injury/blood/procedure, carry no illness into recovery. '
 'For internal illness use stated behavior/expression; invent no cutaway, diagram or anatomical finding.')
PEOPLE_COMPACT=('Depict people/body parts only when the current source requires them; unnamed source actors need no fixed portrait. Do not substitute an empty room for a bodily state. No invented census, bystanders, identities or illness. Authors/statues/portraits are not living actors.')
GRITTY_COMPACT = (
    'Gritty Graphic Novel: visibly DRAWN 2D ink faces and scenery; dark contours, crosshatched fur/chainmail/stone, matte flat color shapes, paper grain. '
    'Muted ochre, brown, olive, slate, dusty blue; sparse deep red. Soft form/hard cast shadows. '
    'Age-correct anatomy, natural hands/drapery. Match reference face, hairline, age, build, scars. '
    'Only story cast/action/setting. No photographic skin, live-action still, 3D, brushwork, cel shading, gloss, captions or speech balloons.'
)
SACRED_COMPACT = (
    'Dark sacred oil painting, old-master canvas with baroque tenebrism: visible brushwork, aged varnish, craquelure, worn gold leaf. '
    'Umber-black frame, one motivated light on faces and the main subject; near-black, burnt umber, bone, tarnished gold, one blood-red accent. '
    'Solemn monumental composition. Symbols and clothing only of the faith and age the story names. Dread through stillness, not gore. '
    'Edge to edge: no picture frame, vignette or border. Not a photograph, 3D render or cartoon.'
)
SURVIVAL_COMPACT = (
    'Survival horror video game cutscene, in-engine 3D render, visibly CG, not a photograph: sculpted game character models, smooth skin shader, crisp assets; portrait references become such models too. Low-key: deep shadow, one small motivated light fitting the place (cold flashlight, fluorescent tube, lamp, candles) keeps the subject readable. '
    'Desaturated green-teal and steel shadows, sickly pale or amber light, rare dark red; rain or cold fog outdoors. '
    'Damp worn surfaces, tense faces, dark depth. '
    'Creatures and blood only when the story calls for them. No game interface, logos or letterbox bars.'
)

# The narrow cartoon style leaves these long photographic safeguards little to do;
# the room goes to the hero's look and the neighboring narration instead.
WARM_SHORT = (
    ('In-world text is allowed only', 'graphic echoes.',
     'Lettering only on a named object when the source calls for it. No captions, balloons, logos, watermarks or sound symbols.'),
    ('One continuous physically coherent view', 'pillarbox.', 'One continuous full-bleed 16:9 view: no panels, collage, borders or frames.'),
)

# What every frame of every style repeats. Given up step by step, and only while the text is too long: first what
# is said twice, then the long wording of a rule, last the narration behind a described frame. People, their
# looks, the place and the action are never touched. The bridge knows the short wording of its three rules.
LADDER = (
    (r'In-world text is allowed only when the source[\s\S]*?(?:graphic echoes|Never draw sound waves, voice trails)\.', 'Lettering only on a named object when the source calls for it. No captions, balloons, logos, watermarks or sound symbols.'),
    (r'One continuous physically coherent view;[\s\S]*?pillarbox\.', 'One continuous full-bleed 16:9 view: no panels, collage, borders or frames.'),
    (r'Full-bleed photograph edge to edge: [^.]*\. ?', ''),
    (r'Match character facial identity and location setting to attached reference images\. ?', ''),
    (r'Show (?:[^.]{0,60}), appropriate to the event through facial expression, gaze, posture and hand tension\. ?', ''),
    (r'Clear subject, grounded anatomy, distinct foreground, midground and background\. ?', ''),
    (r'Preserve the defining form, materials and recognisable details of each attached object or exact-location reference\. ?', ''),
    (r'Keep these references inanimate\. ?', ''),
    (r'Only source-required people/body parts and actions\.[\s\S]*?are not living actors\.', 'Only source-required people; nobody invented.'),
    (r'Full body: head/torso[\s\S]*?omit the lower body\.', 'Whole figures, feet on the ground.'),
    (r'If below-waist anatomy is visible[\s\S]*?fused limbs\.', 'Whole natural bodies.'),
    (r'Show only the source event\. Invent no death[^.]*\.', 'Show only the source event; invent no injury or tragedy.'),
    (r'Preserve source activity and group/single multiplicity\. Generic roles need no fixed portrait\. ?', ''),
    (r'Vary framing only; preserve event[\s\S]*?or anatomy\. ?', ''),
    (r'Narration, for meaning only, never literal: «[^»]*»\.? ?', ''),
)

def units(text):return len(text.encode('utf-16-le'))//2

def pack(prompt, *, budget=BASE_BUDGET):
    packed=_compact(prompt,budget)
    if budget>0:
        body,mark,contract=packed.partition('\nRENDER CONSTRAINTS (never image lettering):')
        for pattern,short in LADDER:
            if units(body+mark+contract)<=budget:break
            body=re.sub(pattern,lambda _:short,body)
        packed=body+mark+contract
    return packed

def _compact(prompt, budget):
    if units(prompt)<=budget:return prompt
    marker='\nFINAL RENDER CONTRACT (scene constraints; never image lettering):\n'
    body,sep,encoded=prompt.partition(marker)
    packed_marker='\nRENDER CONSTRAINTS (never image lettering):'
    body,packed_sep,packed_contract=body.partition(packed_marker)
    body=body.replace(marker_contract(True),MARKER_WIRE).replace(marker_contract(True,WARM_PREFIX),WARM_WIRE).replace(MEDICAL_STORY,MEDICAL_COMPACT)
    body=body.replace(SOURCE_PEOPLE_UNSPECIFIED,PEOPLE_COMPACT)
    body=body.replace(SURVIVAL_FLOW_STYLE,SURVIVAL_COMPACT).replace(SACRED_FLOW_STYLE,SACRED_COMPACT)
    if GRITTY_FLOW_STYLE in body:
        body = body.replace(GRITTY_FLOW_STYLE, GRITTY_COMPACT, 1)
        body = body.replace(
            'Match character illustrative identity and location setting to attached reference images. '
            'Consistent digital art style, painterly rendering, original fictional characters, no celebrities, not a photograph.',
            'Match attached character identities and setting.',
            1,
        )
    # These are application-owned boilerplate, not arbitrary narration spans.
    replacements=[
      (re.escape(PEOPLE_COMPACT),
       'Only source-required people/body parts and actions. Unnamed actors stay generic. No invented census, identity or illness. Mentioned authors/statues/portraits are not living actors.'),
      (re.escape('Match subjects and location setting to attached reference images. Photorealistic, clean crisp focus, cinematic film still.'),
       'Match attached identities and setting. Photorealistic crisp cinematic still.'),
      (re.escape('Preserve their source activity and group/single multiplicity. These are source subjects, not individual portrait identities; no fixed portrait is required for them.'),
       'Preserve source activity and group/single multiplicity. Generic roles need no fixed portrait.'),
      (re.escape('Preserve the face, hands, body plan and wardrobe of the description and matching reference. Add no animal traits or extra limbs.'),
       'Match described/reference face, hands, body and wardrobe. No animal traits or extra limbs.'),
      (r'Full-body composition: show every visible character as a complete, anatomically coherent figure with head, torso, two arms, two complete legs and both feet visibly supported by the floor, ground, stairs, deck or other surface\. Never crop, fade, merge or omit the lower body\.',
       'Full body: head/torso, two arms, two hands, two complete legs and both feet supported by the source surface. Never crop, fade, merge or omit the lower body.'),
      (r'If the frame shows any part of a character below the waist, render the lower body as anatomically complete and physically supported; never create floating torsos, missing legs or fused limbs\.',
       'If below-waist anatomy is visible, keep it complete and supported. No floating torsos, missing legs or fused limbs.'),
      (r'Compose a readable cinematic frame with a clear subject, grounded anatomy and deliberate foreground, midground and background separation\.',
       'Clear subject, grounded anatomy, distinct foreground, midground and background.'),
      (r'Preserve the exact head and hair appearance from the character reference; do not add unrequested hats, caps or headphones\.',
       'Match the reference head and hair. No unrequested hats, caps or headphones.'),
      (r'SPECIES SCALE INVARIANT: use real-world adult dimensions and natural proportions of referenced wildlife; never make animals human-sized, gigantic or miniature\.',
       'SPECIES SCALE INVARIANT: exact adult wildlife size and natural proportions. No human-sized, giant or miniature animals.'),
      (r'Do not invent death, injury, blood, a corpse, predation, attack, suffering or any other tragedy\. Show only the source-described living event\.',
       'Show only the source event. Invent no death, injury, blood, corpse, predation, attack, suffering or tragedy.'),
      (r'Compose a readable hand-drawn scene with a clear subject, simple stick-figure silhouettes and layered illustrated setting\. Match the selected reference identities and setting in the same flat marker drawing language\. Preserve white round heads, simple facial marks and stick limbs; no realistic skin or painted shading\.',
       'Readable layered marker setting. Match attached identities; white round heads, simple facial marks and stick-figure bodies; no realistic skin/shading.'),
      (r'In-world text is allowed only when the source explicitly calls for it, such as period-appropriate writing on a sign, letter, map, document, label or date\.[\s\S]*?Do not invent extra written details\.',
       'In-world text is allowed only when the source explicitly calls for it: period-appropriate lettering physically attached to its named sign/document/map/object, in perspective and material ink/paint. No invented writing, overlays, subtitles, captions, speech/dialogue balloons, UI, watermarks or logos.'),
      (r'Represent voices, music and other sounds only through visible character reactions or physical effects in the environment\. Never draw sound waves, voice trails, audio symbols or decorative graphic echoes\.',
       'Show sound only through visible reactions/physical effects. Never draw sound waves, voice trails, audio symbols or graphic echoes.'),
      (r'One single full-frame image only: one continuous camera view and physically coherent space\. Never make a split screen, diptych, triptych, comic panels, collage, contact sheet or building cross-section\. Every subject and animal must be one intact continuous physically plausible form without broken geometry\.',
       'One continuous physically coherent view; intact plausible subjects/animals. No split screen, diptych/triptych, panels, collage, contact sheet or building cross-section.'),
      (r'Full-bleed 16:9 image\. The scene must fill the entire canvas edge to edge\. No white borders, margins, matting, frames, rounded corners, inset portrait, letterbox or pillarbox\.',
       'Full-bleed 16:9 image, edge to edge. No borders/margins/matting/frames/rounded corners/insets/letterbox/pillarbox.'),
      (r'Vary framing across adjacent images\. Camera choice changes composition only\. Preserve the source event, period, participants and uncertainty\. Keep the required action and all required participants readable; widen the shot if necessary\. For object-only scenes focus on the object, not a face\. Do not invent a patient, doctor, symptom, injury, blood, procedure, instrument or anatomical detail to make the image dramatic\.',
       'Vary framing only; preserve event, era, actors and uncertainty. Widen for required action/actors. Object-only: focus on object. Invent no patient, doctor, symptom, injury, blood, procedure, instrument or anatomy.'),
    ]
    for pattern,replacement in replacements:body=re.sub(pattern,lambda _:replacement,body)
    if WARM_WIRE in body:
        for start, end, short in WARM_SHORT:
            body = re.sub(re.escape(start) + r'.*?' + re.escape(end), lambda _m: short, body, count=1, flags=re.S)
    if 'Draw exactly this: ' in body:        # the frame already says what to show instead of an abstract line
        body=body.replace('If the line is abstract, show one telling object, detail or simple visual metaphor from this story, not the general room again. ','')
        if units(body)>budget:body=re.sub(r'Narration, for meaning only, never literal: «[^»]*»\.? ?','',body)
        # Still too long: give up repeated reminders one by one, never the people, the place or the action.
        for spare in ('Match attached identities and setting in this same drawing style. ','Keep the reference headwear, or its absence. ',
                      'Both feet stand on the ground; never crop the lower body. ',' Never draw them, not even as a vision, portrait or reflection.'):
            if units(body)>budget:body=body.replace(spare,' ' if spare[0]==' ' else '')
    if packed_sep:
        body+=packed_marker+packed_contract
    if sep:
        contract=json.loads(encoded)
        # Hashes, proof excerpts and audit-process prose do not direct pixels.
        # Keep every visual field, exclusion, editorial/manual decision and its
        # exact values; omit a repeated exact direction only if already present.
        evidence=contract.get('source_evidence') or {}
        compact={k:v for k,v in contract.items() if k not in ('version','audit_contract_hash','source_evidence','evidence_policy')}
        if compact.get('manual_decision')=={'applied':False,'direction':None}:compact.pop('manual_decision')
        normalized=lambda text:' '.join(str(text).replace('@','').split())
        if isinstance(compact.get('direction'),str) and normalized(compact['direction']) in normalized(body):compact.pop('direction')
        quote=evidence.get('quote')
        if isinstance(quote,str) and normalized(quote) not in normalized(body) and not any(normalized(quote) in normalized(v) for v in compact.values()):compact['source_quote']=quote
        manual = compact.get('manual_decision')
        if isinstance(manual, dict) and isinstance(manual.get('direction'), str):
            if normalized(manual['direction']) and normalized(manual['direction']) in normalized(body):
                # Preserve editorial precedence/applied flag, transport exact text once.
                compact['manual_decision'] = {k: v for k, v in manual.items() if k != 'direction'}
        for key in ('location','spatial_place','period'):
            if isinstance(compact.get(key),str) and normalized(compact[key]) in normalized(body):compact.pop(key)
        if compact.get('free_design')==['lighting','framing','minor decoration','background headcount unless source-critical']:
            compact.pop('free_design')  # application default design freedom, no source fact
        if compact.get('precedence')==['exact_source_and_explicit_editorial_decision','agreed_scene_contract','style_and_composition']:
            compact.pop('precedence');body+=' Source/editorial constraints override style.'
        encoded=json.dumps(compact,ensure_ascii=False,separators=(',',':'),sort_keys=True)
        body+='\nRENDER CONSTRAINTS (never image lettering):'+encoded
    return body
