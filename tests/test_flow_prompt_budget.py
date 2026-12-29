import json
import unittest

from imagegen.flow_prompt_budget import BASE_BUDGET, pack, units
from imagegen.visual_style import GRITTY_FLOW_STYLE


class FlowPromptBudgetTests(unittest.TestCase):
    def test_compacts_builtin_style_while_preserving_source_and_constraints(self):
        direction = "The rider raises her left hand beside the white dragon. " * 49
        contract = {
            "participants": ["rider", "dragon"],
            "direction": direction,
            "source_evidence": {"quote": "Только левую руку она подняла."},
            "forbidden": ["no human anatomy on the dragon"],
        }
        prompt = (
            GRITTY_FLOW_STYLE + ". " + direction +
            "Match character illustrative identity and location setting to attached reference images. "
            "Consistent digital art style, painterly rendering, original fictional characters, no celebrities, not a photograph."
            "\nFINAL RENDER CONTRACT (scene constraints; never image lettering):\n" + json.dumps(contract, ensure_ascii=False)
        )
        self.assertGreater(units(prompt), BASE_BUDGET)
        packed = pack(prompt)
        self.assertLessEqual(units(packed), BASE_BUDGET)
        self.assertIn(direction, packed)
        self.assertIn("Gritty Graphic Novel", packed)
        self.assertIn("no human anatomy on the dragon", packed)
        self.assertIn("Только левую руку она подняла.", packed)
        self.assertIn('"participants":["rider","dragon"]', packed)
        self.assertEqual(pack(packed), packed)

    def test_unique_oversized_source_is_still_over_budget(self):
        source = "Exact source. " * 400
        self.assertEqual(pack(source), source)
        self.assertGreater(units(pack(source)), BASE_BUDGET)

    def test_repeated_rules_give_way_before_the_picture_does(self):
        import re
        from imagegen.flow_prompt_budget import LADDER, READY_BUDGET
        rules = ('Full-bleed photograph edge to edge: no vignette, film gate, border or screen frame. Clear subject, grounded anatomy, distinct foreground, midground and background. '
                 'Match character facial identity and location setting to attached reference images. Keep these references inanimate. '
                 'In-world text is allowed only when the source explicitly calls for it: lettering attached to its named object. No invented writing. '
                 'Show sound only through visible reactions/physical effects. Never draw sound waves, voice trails, audio symbols or graphic echoes. '
                 'One continuous physically coherent view; intact plausible subjects/animals. Full-bleed 16:9 image, edge to edge. No borders/letterbox/pillarbox. ')
        action = 'Draw exactly this: @Мария держит письмо у окна. Setting: Дом. '
        own = 'Muted colors of the chosen style. ' * 86
        prompt = own + action + rules
        self.assertGreater(units(prompt), BASE_BUDGET)
        packed = pack(prompt)
        self.assertLessEqual(units(packed), READY_BUDGET)
        self.assertIn(own.strip(), packed)
        self.assertIn(action.strip(), packed)
        # The bridge recognises its three rules, or it would add the long ones again.
        for known in ('In-world text is allowed only when|Lettering only on', 'Never draw sound waves|sound symbols', 'Full-bleed 16:9'):
            self.assertTrue(re.search(known, packed, re.I), known)
        self.assertEqual(pack(packed), packed)
