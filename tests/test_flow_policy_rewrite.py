import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from imagegen import flow_policy_rewrite as rewrite


class FakeSdk:
    def __init__(self, reply):
        self.reply, self.calls = reply, []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.calls.append(kwargs)
        message = SimpleNamespace(content=json.dumps({'prompt': self.reply}))
        return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason='stop')])

    def close(self):
        pass


class FlowPolicyRewriteTests(unittest.TestCase):
    def test_refused_prompt_is_softened_once_and_cached(self):
        with tempfile.TemporaryDirectory() as root:
            service = SimpleNamespace(root=Path(root))
            sdk = FakeSdk('Margarita in a long dark cloak at the ball.')
            with mock.patch('imagegen.material_search.ai_stock.api_key', lambda _: 'key'):
                first = rewrite.soften(service, 'Naked Margarita at the ball.', 'policy', 1, sdk_factory=lambda _: sdk)
                again = rewrite.soften(service, 'Naked Margarita at the ball.', 'policy', 1, sdk_factory=lambda _: sdk)
            self.assertEqual(first, 'Margarita in a long dark cloak at the ball.')
            self.assertEqual(again, first)
            self.assertEqual(len(sdk.calls), 1)
            self.assertEqual(json.loads(sdk.calls[0]['messages'][1]['content'])['attempt'], 1)

    def test_no_key_or_unchanged_prompt_is_reported(self):
        service = SimpleNamespace(root=None)
        with mock.patch('imagegen.material_search.ai_stock.api_key', lambda _: ''):
            with self.assertRaises(rewrite.RewriteUnavailable):
                rewrite.soften(service, 'x', '', 1)
        with mock.patch('imagegen.material_search.ai_stock.api_key', lambda _: 'key'):
            with self.assertRaises(rewrite.RewriteUnavailable):
                rewrite.soften(service, 'same', '', 1, sdk_factory=lambda _: FakeSdk('same'))


if __name__ == '__main__':
    unittest.main()
