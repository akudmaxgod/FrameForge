import unittest
from unittest.mock import patch

from imagegen.backend_availability import GEMINI_DISABLED
from imagegen.google_keys import GeminiKeyPool, GeminiPoolError
from imagegen.google_queue import GoogleQueue
from imagegen.domain import DomainError
from imagegen.providers import GeminiOmniFlashProvider, GoogleNanoBananaProvider, ProviderError


class DisabledGeminiTests(unittest.TestCase):
    @patch('urllib.request.urlopen', side_effect=AssertionError('network used'))
    def test_disabled_entry_points_do_not_use_network(self, network):
        for provider in (GeminiOmniFlashProvider, GoogleNanoBananaProvider):
            with self.assertRaisesRegex(ProviderError, GEMINI_DISABLED):
                provider()
        with self.assertRaisesRegex(GeminiPoolError, GEMINI_DISABLED):
            GeminiKeyPool().json('https://fixture.invalid')
        queue = object.__new__(GoogleQueue)
        with self.assertRaisesRegex(DomainError, GEMINI_DISABLED):
            queue.run_once()
        with self.assertRaisesRegex(DomainError, GEMINI_DISABLED):
            queue.submit('https://fixture.invalid', {}, project='fixture', model='fixture', category='api')
        network.assert_not_called()


class DisabledComfyTests(unittest.TestCase):
    @patch('imagegen.runtime.spawn', side_effect=AssertionError('process used'))
    @patch('urllib.request.urlopen', side_effect=AssertionError('network used'))
    def test_disabled_runtime_and_provider_do_not_use_io(self, network, spawn):
        from imagegen.backend_availability import COMFY_DISABLED
        from imagegen.providers import ComfyProvider
        from imagegen.runtime import RuntimeManager

        with self.assertRaisesRegex(ProviderError, COMFY_DISABLED):
            ComfyProvider('http://127.0.0.1:8188')
        with self.assertRaisesRegex(ProviderError, COMFY_DISABLED):
            object.__new__(RuntimeManager).ensure_comfy({})
        network.assert_not_called()
        spawn.assert_not_called()


class HistoricalGenerationTests(unittest.TestCase):
    def test_disabled_provider_history_can_still_be_opened(self):
        from tempfile import TemporaryDirectory
        from imagegen.service import Service

        with TemporaryDirectory() as root:
            service = Service(root)
            project = service.create_project({
                'title': 'Historical providers', 'story': 'A door opens.',
                'style': 'realistic', 'mode': 'characters',
            })
            expected = {}
            with service.db.transaction() as conn:
                for provider, backend in (('gemini', 'google_nanobanana'), ('comfyui', 'comfy')):
                    generation_id = service.insert_generation(conn, project['id'], 'scene', {
                        'profile': {'image_backend': backend},
                    })
                    conn.execute(
                        "UPDATE generations SET provider_id=?, state='succeeded' WHERE id=?",
                        (provider, generation_id),
                    )
                    expected[generation_id] = (provider, backend)
            rows = Service(root).detail(project['id'])['generations']
            self.assertEqual({
                row['id']: (row['provider_id'], row['snapshot']['profile']['image_backend'])
                for row in rows
            }, expected)
