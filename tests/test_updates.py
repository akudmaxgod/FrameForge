import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from imagegen.domain import DomainError
from imagegen.flow_link import discover, flow_link_state, select_link
from imagegen.updates import Updates, release_notes, version


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(tempfile.mkdtemp())
        (self.root/'VERSION').write_text('0.3.0')
        self.updates=Updates(self.root)

    def test_version_notes_and_cached_network_errors(self):
        self.assertGreater(version('0.10.0'),version('0.9.9'))
        self.assertEqual(release_notes('## 0.3.1 · Today\n- Change\n## 0.3.0\n- Older','0.3.1'),'Change')
        with patch('imagegen.updates.find_git',return_value=None), patch.object(self.updates,'download',side_effect=OSError) as get:
            self.assertTrue(self.updates.state()['check_error'])
            self.updates.state()
            get.assert_called_once_with('VERSION')
            self.updates.state(force=True)
            self.assertEqual(get.call_count,2)

    def test_apply_checks_activity_mode_and_local_edits(self):
        with patch.object(self.updates,'mode',return_value='developer'), patch.object(self.updates,'git') as git:
            with self.assertRaisesRegex(ValueError,'анализ'):
                self.updates.apply(lambda:'анализ')
            with self.assertRaisesRegex(ValueError,'origin/main'):
                self.updates.apply()
            git.assert_not_called()
        with patch.object(self.updates,'mode',return_value='clone'), patch.object(self.updates,'git',return_value=' M README.md') as git:
            with self.assertRaisesRegex(ValueError,'локальные'):
                self.updates.apply()
            git.assert_called_once_with('status','--porcelain','--untracked-files=no')

    def test_apply_fetches_fixed_commit_and_updates_dependencies(self):
        (self.root/'requirements.txt').touch()
        target='4' * 40
        with patch.object(self.updates,'mode',return_value='clone'), patch.object(
            self.updates,'git',side_effect=['','',target,'0.3.1','requirements.txt','','']
        ) as git, patch('imagegen.updates.subprocess.run') as pip:
            self.assertEqual(self.updates.apply()['version'],'0.3.1')
        git.assert_any_call('fetch','origin',timeout=120)
        git.assert_any_call('merge','--ff-only','--no-overwrite-ignore',target,timeout=120)
        self.assertEqual(pip.call_args.args[0][-2:],['-r','requirements.txt'])


class FlowLinkTests(unittest.TestCase):
    def test_auto_link_requires_a_tool_path_and_never_replaces_existing_link(self):
        settings={}
        app=SimpleNamespace(service=SimpleNamespace(settings=lambda:settings,save_settings=settings.update),
                            flow_link_auto=None, flow_link_candidate=None)
        with self.assertRaises(DomainError):
            discover(app,{'path':'/project/one/tool/first?q=private'})
        discover(app,{'path':'/project/one/tool/first'})
        original=settings['flow_project_url']
        self.assertTrue(flow_link_state(app)['automatic'])
        discover(app,{'path':'/project/two/tool/second'})
        self.assertEqual(settings['flow_project_url'],original)
        state=flow_link_state(app)
        select_link(app,{'role':'backup','url':state['candidate']})
        self.assertEqual(settings['flow_project_url'],original)
        self.assertTrue(settings['flow_backup_project_url'].endswith('/two/tool/second'))
