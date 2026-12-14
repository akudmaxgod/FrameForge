import unittest

from imagegen.shared_nlp.models import SourceSpan
from imagegen.shared_nlp.speech import inside_direct_speech


class SharedNLPTests(unittest.TestCase):
    def test_source_span_round_trips_exact_narration(self):
        text = 'Он увидел реку.'
        span = SourceSpan(start=10, end=14, text='реку')
        self.assertEqual(text[span.start:span.end], span.text)
        self.assertEqual(SourceSpan.from_dict(span.to_dict()), span)

    def test_direct_speech_is_distinguished_from_visible_narration(self):
        text = 'Анна вошла. «Пётр уже ушёл», сказала она.'
        self.assertFalse(inside_direct_speech(text, text.index('Анна')))
        self.assertTrue(inside_direct_speech(text, text.index('Пётр')))
        self.assertFalse(inside_direct_speech(text, text.index('сказала')))

    def test_sourcespan_invariants(self):
        """Tests that SourceSpan enforces non-negative indices and validates against raw text."""
        raw = "Катя вошла в комнату. Она увидела старинные часы."
        span = SourceSpan(start=0, end=4, text="Катя")
        self.assertTrue(span.validate_against(raw))

        bad_span = SourceSpan(start=0, end=4, text="Оля")
        self.assertFalse(bad_span.validate_against(raw))

        with self.assertRaises(ValueError):
            SourceSpan(start=-1, end=5, text="Катя")

        with self.assertRaises(ValueError):
            SourceSpan(start=10, end=5, text="Катя")
