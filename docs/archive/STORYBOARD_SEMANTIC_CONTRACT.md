# Semantic storyboard contract

This contract is the source of truth between story analysis, reference selection, prompt assembly, Flow submission, and regression tests.

## 1. A scene has a visual fact, not a prose summary

Every scene must declare one of these visual modes:

- `observation`: one or more subjects are physically visible and act in the frame.
- `comparison`: the named subjects are physically visible together in one coherent space.
- `anonymous_interview`: an explicitly described one-off role is visible; it has no permanent `character_id`.
- `environment`: a real setting or non-living event is visible; there are no people.

Narration, quotations, a title, a camera movement, a hypothetical comparison, and an entity discussed by a speaker are not visual subjects. They must be translated into a supported physical image or the candidate scene must be rejected before saving.

## 2. Subject ledger

For each scene the analysis must distinguish:

- `visual_subjects`: the only entities allowed to receive identity references.
- `mentioned_subjects`: entities discussed, compared, remembered, or narrated about; never references by themselves.
- `anonymous_actor`: `none`, `one_off`, or a scoped continuity ID such as `passerby-1`.

A recurring human/animal receives its Cast Bible ID only when it is in `visual_subjects`. An anonymous actor requires a concrete source role such as passerby, nurse, or guard. A pronoun, narrator, or generic crowd never creates an actor.

## 3. Reference contract

- Reference IDs come only from `visual_subjects`.
- Each asset may be included once.
- A comparison may use at most two character references; an environment reference is added only when the location is physically established.
- A request records scene revision, model, subject IDs, reference count and asset IDs before Flow is called.
- SDK/API failures are diagnostics, never evidence that the composition is wrong and never an unbounded retry trigger.

## 4. Required preflight checks

Before a scene can be sent to Flow:

1. The subject ledger agrees with `characters`, `character_ids`, `visible_people`, and references.
2. A one-off human is explicitly supported by the quoted source and has one stable scoped identity across adjacent shots.
3. No prompt contains a storyboard, title card, subtitle, dialogue, montage, or split-screen instruction.
4. Every animal reference matches the source morphology; ambiguous Russian forms such as `ворона` and `вороны` are resolved from grammar and visual continuity, never from a default gender guess.
5. The saved request fingerprint can be compared with any SDK failure.

## 5. Regression story: raven and crow

The opening must be planned as: a text-free myth atmosphere; one anonymous passerby in the question and answer shots; a factual correction with the two real birds; then separate, continuous study of the raven and the hooded crow. It must not create title cards, a random host, a human arm for “imagine”, invented chicks, a literal clothing costume, or a substitute species such as a siskin for a jay.
