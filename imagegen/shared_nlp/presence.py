"""Identify whether an entity mentioned in the source is visibly present."""
from __future__ import annotations

import re
from typing import Dict, List, Set, Tuple

from .models import DocumentIR, EntityIR, EntityModalityV3, EntityType, EventEntityPresenceIR, EventIR, MentionIR, PresenceRole, SyntacticRole
from .nlp import ParsedDocument, RussianNLPAdapter


RE_VOICE_ONLY = re.compile(
    r"\b(?:по\s+телефону|в\s+трубке|по\s+рации|по\s+связи|голос\s+в\s+динамике|"
    r"раздался\s+голос|прозвучал\s+голос|голос\s+\w+\s+прозвучал|голос\s+\w+\s+раздался|"
    r"голос\s+из\s+рации|голос\s+из\s+трубки|по\s+интеркому|по\s+громкой\s+связи|по\s+аудиосвязи)\b",
    re.IGNORECASE
)


RE_PERCEIVED_VOICE = re.compile(
    r"\b(?:почудилось|послышалось|в\s+голове|внутренний\s+голос|галлюцинация|голос\s+в\s+мыслях|привиделось)\b",
    re.IGNORECASE
)


RE_PHYSICAL_ACTION = re.compile(
    r"\b(?:вош[её]л|вошла|вошли|выш[её]л|вышла|вышли|сел|села|сели|встал|встала|встали|"
    r"подош[её]л|подошла|подошли|взял|взяла|взяли|открыл|открыла|открыли|улыбнулся|улыбнулась|улыбнулись|"
    r"посмотрел|посмотрела|посмотрели|шагнул|шагнула|шагнули|сделал|сделала|сделали|"
    r"бежал|бежала|бежали|стоял|стояла|стояли|шёл|шла|шли|ждал|ждала|ждали|спросил|спросила|спросили|"
    r"ответил|ответила|ответили|поднял|подняла|подняли|закрутил|закрутила|нажал|нажала|"
    r"прожил|прожила|прожили)\w*\b",
    re.IGNORECASE
)


ANIMAL_KEYWORDS = {
    "собака", "кот", "кошка", "пес", "пёс", "щенок", "котенок", "котёнок",
    "лошадь", "конь", "волк", "медведь", "лиса", "тигр", "лев", "орел", "орёл",
    "птица", "ворон", "ворона", "змея", "кит", "дельфин", "акула", "олень",
    "заяц", "кролик", "овца", "коза", "козел", "козёл", "баран", "ягненок", "ягнёнок",
    "корова", "бык", "теленок", "телёнок", "свинья", "поросенок", "поросёнок",
    "рыба", "скот", "животное", "зверь", "гусь", "утка", "курица", "петух",
    "мышь", "крыса", "обезьяна", "слон", "верблюд", "осел", "осёл", "мул"
}


class PresenceClassifier:
    """Classifies mention modality and assigns presence records across events."""

    def __init__(self, nlp: RussianNLPAdapter):
        self.nlp = nlp

    def classify_and_link(
        self,
        doc_ir: DocumentIR,
        full_text: str,
        mentions: List[MentionIR],
        entities: List[EntityIR],
        parsed_doc: ParsedDocument,
    ) -> List[EventEntityPresenceIR]:
        """Classifies each mention in its event and links presences into EventIR and DocumentIR."""
        mention_to_ent = {mid: ent for ent in entities for mid in ent.mention_ids}
        event_map = {ev.event_id: ev for ev in doc_ir.events}
        all_presences: List[EventEntityPresenceIR] = []
        entity_modality_history: Dict[str, List[EntityModalityV3]] = {ent.entity_id: [] for ent in entities}

        for ev in doc_ir.events:
            ev.presences = []  # Reset authoritative collection

        for m in mentions:
            if not m.event_id or m.event_id not in event_map:
                continue

            ev = event_map[m.event_id]
            ent = mention_to_ent.get(m.mention_id)
            if not ent:
                continue

            modality, physical_presence, role = self._classify_mention_modality(
                m, ent, ev, parsed_doc, full_text
            )

            pres_id = f"pres_{ev.event_id}_{m.mention_id}"
            presence = EventEntityPresenceIR(
                presence_id=pres_id,
                event_id=ev.event_id,
                entity_id=ent.entity_id,
                mention_id=m.mention_id,
                modality=modality,
                physical_presence=physical_presence,
                role=role,
                evidence_spans=[m.span],
            )
            all_presences.append(presence)
            ev.presences.append(presence)
            entity_modality_history[ent.entity_id].append(modality)

            # Link into EventIR
            if ent.entity_id not in ev.mentioned_entity_ids:
                ev.mentioned_entity_ids.append(ent.entity_id)

            if physical_presence and role == PresenceRole.ACTOR and ent.entity_type in (EntityType.PERSON, EntityType.ANIMAL, EntityType.CREATURE):
                if ent.entity_id not in ev.actor_ids:
                    ev.actor_ids.append(ent.entity_id)

            if ev.event_type == "comparison":
                if ent.entity_id not in ev.subject_entity_ids:
                    ev.subject_entity_ids.append(ent.entity_id)
                if len(ev.subject_entity_ids) > 1 and ent.entity_id not in ev.comparison_target_ids:
                    ev.comparison_target_ids.append(ent.entity_id)

        # Update entity summary modality
        for ent in entities:
            modalities = entity_modality_history.get(ent.entity_id, [])
            if any(m == EntityModalityV3.PHYSICAL for m in modalities):
                ent.modality = EntityModalityV3.PHYSICAL
            elif modalities:
                ent.modality = modalities[0]

        return all_presences

    def _classify_mention_modality(
        self,
        mention: MentionIR,
        entity: EntityIR,
        event: EventIR,
        parsed_doc: ParsedDocument,
        full_text: str,
    ) -> Tuple[EntityModalityV3, bool, PresenceRole]:
        """Syntactically classifies mention modality, physical presence, and role."""
        if entity.entity_type in (EntityType.VEHICLE, EntityType.OBJECT):
            role = PresenceRole.SUBJECT if mention.syntactic_role == SyntacticRole.SUBJECT else PresenceRole.OBJECT
            return EntityModalityV3.OBJECT, True, role
        elif entity.entity_type == EntityType.LOCATION:
            return EntityModalityV3.LOCATION, True, PresenceRole.MENTIONED
        elif entity.entity_type == EntityType.ORGANIZATION:
            return EntityModalityV3.ORGANIZATION, True, PresenceRole.MENTIONED

        # Person, animal, creature
        tok_by_id = parsed_doc.token_by_id
        natasha_doc = parsed_doc.natasha_doc

        m_tokens = parsed_doc.find_tokens_in_span(mention.span.start, mention.span.end)
        m_tok = m_tokens[-1] if m_tokens else None
        parent = tok_by_id.get(m_tok.head_id) if m_tok and m_tok.head_id in tok_by_id else None

        parent_lemma = self.nlp.analyze_token_morph(parent.text.lower()).lemma if parent else ""

        DEPICTION_NOUNS = {
            "фотография", "фото", "снимок", "портрет", "картина", "рисунок",
            "изображение", "холст", "экран", "монитор", "статуя", "бюст", "памятник", "кадр"
        }
        DEPICTION_VERBS = {"изобразить", "нарисовать", "запечатлеть", "показать"}
        VOICE_NOUNS = {"голос", "звук", "шёпот", "шепот", "крик", "возглас"}
        TRANSMISSION_LEMMAS = {
            "телефон", "рация", "трубка", "динамик", "громкоговоритель", "интерком",
            "мегафон", "радио", "связь", "аудиосвязь", "эфир"
        }
        MEMORY_VERBS = {"вспомнить", "вспоминать", "подумать", "думать", "помнить", "забыть"}

        # A person named inside quoted speech or a written note is a discourse
        # reference. Physical presence must be established by the surrounding
        # narration, never inferred from the quote itself.
        from imagegen.shared_nlp.speech import inside_direct_speech
        if inside_direct_speech(full_text, mention.span.start):
            return EntityModalityV3.MENTIONED, False, PresenceRole.MENTIONED
        paragraph_start = max(full_text.rfind("\n\n", 0, mention.span.start), -2) + 2
        if re.match(r"\s*[—–-]\s*", full_text[paragraph_start:mention.span.start]):
            return EntityModalityV3.MENTIONED, False, PresenceRole.MENTIONED
        # Screenplay dialogue often has no quotation marks: an uppercase
        # speaker heading is followed by a blank line and then the utterance.
        # A name used inside that utterance is an addressee/reference, not a
        # newly visible copy of the person.
        before_paragraph = full_text[:paragraph_start].rstrip()
        prior_blocks = [b.strip() for b in re.split(r"\n\s*\n", before_paragraph) if b.strip()]
        if prior_blocks:
            candidate = prior_blocks[-1]
            if candidate.startswith("(") and candidate.endswith(")") and len(prior_blocks) > 1:
                candidate = prior_blocks[-2]
            if (re.fullmatch(r"[A-ZА-ЯЁ][A-ZА-ЯЁ\s.-]{1,60}", candidate)
                    and mention.text.casefold() not in candidate.casefold()):
                return EntityModalityV3.MENTIONED, False, PresenceRole.MENTIONED
        if "first_person_narrator" in entity.attributes:
            return EntityModalityV3.PHYSICAL, True, PresenceRole.ACTOR
        if re.search(r"\bникогда\b[^.!?]{0,40}\bне\s+рассказ\w*", event.span.text.lower()):
            return EntityModalityV3.MENTIONED, False, PresenceRole.MENTIONED

        # 1. Syntactic Depiction
        if parent and (parent_lemma in DEPICTION_NOUNS or parent.text.lower() in DEPICTION_NOUNS):
            return EntityModalityV3.DEPICTED, False, PresenceRole.MENTIONED
        if parent and parent_lemma in DEPICTION_VERBS:
            return EntityModalityV3.DEPICTED, False, PresenceRole.MENTIONED
        if m_tok:
            children = parsed_doc.get_children_tokens(m_tok)
            for ch in children:
                ch_lemma = self.nlp.analyze_token_morph(ch.text.lower()).lemma
                if ch_lemma in DEPICTION_NOUNS:
                    return EntityModalityV3.DEPICTED, False, PresenceRole.MENTIONED

        # 2. Syntactic Voice
        if parent and (parent_lemma in VOICE_NOUNS or parent.text.lower() in VOICE_NOUNS):
            ev_text_lower = event.span.text.lower()
            has_channel = any(ch in ev_text_lower for ch in TRANSMISSION_LEMMAS)
            has_imagination = any(im in ev_text_lower for im in ("почудилось", "в голове", "галлюцинация", "в мыслях", "внутренний голос"))

            if has_channel:
                return EntityModalityV3.VOICE_ONLY, False, PresenceRole.SPEAKER
            elif has_imagination:
                return EntityModalityV3.PERCEIVED_VOICE, False, PresenceRole.MENTIONED
            else:
                return EntityModalityV3.VOICE_ONLY, False, PresenceRole.SPEAKER

        # 2b. Syntactic Perception / Hallucination
        curr = parent
        seen_toks: Set[str] = set()
        while curr and curr.id not in seen_toks and len(seen_toks) < 15:
            seen_toks.add(curr.id)
            curr_lemma = self.nlp.analyze_token_morph(curr.text.lower()).lemma
            if curr_lemma in ("почудиться", "показаться", "привидеться", "пригрезиться", "мерещиться") or curr.text.lower() in ("почудилось", "показалось", "привиделось"):
                return EntityModalityV3.PERCEIVED_VOICE, False, PresenceRole.MENTIONED
            curr = tok_by_id.get(curr.head_id) if curr.head_id in tok_by_id and curr.head_id != curr.id else None

        # 3. Deceased Mention
        if parent and parent_lemma in ("могила", "память"):
            return EntityModalityV3.DECEASED_MENTION, False, PresenceRole.MENTIONED
        if m_tok:
            children = parsed_doc.get_children_tokens(m_tok)
            for ch in children:
                ch_lemma = self.nlp.analyze_token_morph(ch.text.lower()).lemma
                if ch_lemma in ("погибший", "умерший", "покойный", "скончавшийся"):
                    return EntityModalityV3.DECEASED_MENTION, False, PresenceRole.MENTIONED

        # 4. Syntactic Memory / Topic Mention
        TOPIC_PREPOSITIONS = ("о", "об", "обо", "про", "насчёт", "насчет")
        if m_tok:
            children = parsed_doc.get_children_tokens(m_tok)
            prep_child = next((t for t in children if t.rel == "case" and t.text.lower() in TOPIC_PREPOSITIONS), None)
            if prep_child:
                return EntityModalityV3.MENTIONED, False, PresenceRole.MENTIONED

        if parent and parent_lemma in MEMORY_VERBS:
            if m_tok and m_tok.rel in ("obl", "obj", "nmod"):
                return EntityModalityV3.MENTIONED, False, PresenceRole.MENTIONED

        # 4b. Mention in inquiry question clause
        ev_text = event.span.text
        if "?" in ev_text:
            q_pos = ev_text.find("?")
            m_rel_start = mention.span.start - event.span.start
            if 0 <= m_rel_start < q_pos:
                q_clause = ev_text[:q_pos].lower()
                clean_q = re.sub(r"^[—–»«\s\-]+", "", q_clause)
                if any(clean_q.startswith(w) for w in ("где ", "куда ", "что с ", "почему ", "откуда ", "как там ")):
                    return EntityModalityV3.MENTIONED, False, PresenceRole.MENTIONED

        # 5. Dialogue quotation mention
        m_rel_start = mention.span.start - event.span.start
        if 0 <= m_rel_start < len(ev_text):
            quote_match = re.search(r"^[—–-]\s*([^—–-]+?)[—–-]", ev_text)
            if quote_match and mention.span.start < event.span.start + quote_match.end(1):
                if mention.syntactic_role in (SyntacticRole.OBJECT, SyntacticRole.OBLIQUE):
                    return EntityModalityV3.MENTIONED, False, PresenceRole.MENTIONED

        COGNITIVE_EPISTEMIC_VERBS = {
            "различать", "изучать", "исследовать", "заметить", "представить",
            "считать", "полагать", "знать", "установить", "понять", "спросить",
            "позволить", "показать", "рассказать", "обнаружить", "сравнивать",
            "сравнить", "потребовать", "означать", "называть", "назвать"
        }

        # 6. Physical presence
        # Names inside a sender attribution are references, not bodies in the room.
        sender_context = full_text[max(0, event.span.start - 160):mention.span.end].lower()
        if re.search(r"(?:сообщени\w*|мессенджер\w*|письм\w*)", sender_context) and re.search(r"\bот\s+(?:неко\w*\s+)?[«\"\s]*$", full_text[event.span.start:mention.span.start].lower()):
            return EntityModalityV3.MENTIONED, False, PresenceRole.MENTIONED

        if (mention.syntactic_role != SyntacticRole.SUBJECT and parent
                and parent_lemma in COGNITIVE_EPISTEMIC_VERBS and not RE_PHYSICAL_ACTION.search(ev_text)):
            return EntityModalityV3.MENTIONED, False, PresenceRole.MENTIONED

        if mention.syntactic_role == SyntacticRole.SUBJECT:
            return EntityModalityV3.PHYSICAL, True, PresenceRole.ACTOR

        mention_prefix = full_text[max(event.span.start, mention.span.start - 4):mention.span.start].lower()
        if re.search(r"\bс\s*$", mention_prefix) and RE_PHYSICAL_ACTION.search(ev_text):
            return EntityModalityV3.PHYSICAL, True, PresenceRole.ACTOR

        if RE_PHYSICAL_ACTION.search(ev_text) and mention.syntactic_role not in (SyntacticRole.ATTRIBUTE, SyntacticRole.LOCATION):
            return EntityModalityV3.PHYSICAL, True, PresenceRole.ACTOR

        return EntityModalityV3.MENTIONED, False, PresenceRole.MENTIONED
