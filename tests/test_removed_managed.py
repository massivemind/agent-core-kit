"""An agent or skill the kit no longer ships is not left silently active: --sync names it and --check reports it as
drift until the user confirms with --sync --archive-removed, which moves it into the run's backup (restorable)."""
import json
import os
import shutil
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_install import Sandbox, read  # noqa: E402

SKILL, AGENT = 'recover-background-work', 'researcher.md'


class Removed(Sandbox):
    def drop_from_kit(self):
        aside = os.path.join(self.tmp, 'aside')
        os.makedirs(aside)
        shutil.move(os.path.join(self.kit, 'skills', SKILL), os.path.join(aside, SKILL))
        shutil.move(os.path.join(self.kit, 'claude', 'agents', AGENT), os.path.join(aside, AGENT))

    def installed(self):
        return (os.path.exists(os.path.join(self.claude, 'skills', SKILL)),
                os.path.exists(os.path.join(self.home, '.agents', 'skills', SKILL)),
                os.path.exists(os.path.join(self.claude, 'agents', AGENT)))

    def test_without_confirmation_they_are_named_and_count_as_drift(self):
        self.ok()
        self.drop_from_kit()
        out = self.ok('--sync')
        self.assertIn('--archive-removed', out.stdout)
        self.assertEqual(self.installed(), (True, True, True))
        check = self.install('--check')
        self.assertEqual(check.returncode, 1, check.stdout)
        self.assertIn(SKILL, check.stdout)
        self.assertIn(AGENT, check.stdout)

    def test_with_confirmation_they_are_archived_into_the_backup(self):
        self.ok()
        self.drop_from_kit()
        out = self.ok('--sync', '--archive-removed')
        self.assertEqual(self.installed(), (False, False, False), out.stdout)
        newest = os.path.join(self.local, 'backups', self.backups()[-1])
        self.assertTrue(os.path.isfile(os.path.join(newest, 'claude', 'skills', SKILL, 'SKILL.md')))
        self.assertTrue(os.path.isfile(os.path.join(newest, 'claude', 'agents', AGENT)))
        self.assertIn('in sync', self.ok('--check').stdout)

    def test_a_skill_of_the_users_own_is_never_archived(self):
        own = os.path.join(self.claude, 'skills', 'my-skill', 'SKILL.md')
        self.ok()
        self.drop_from_kit()
        self.ok('--sync', '--archive-removed')
        self.assertTrue(os.path.isfile(own))
        self.assertTrue(os.path.isfile(os.path.join(self.claude, 'agents', 'my-agent.md')))

    def test_a_manifest_entry_that_leaves_its_folder_is_refused(self):
        self.ok()
        agents = os.path.join(self.claude, 'agents')
        manifest = os.path.join(agents, '.agent-core-manifest.json')
        data = json.loads(read(manifest))
        data['managed'].append('../keep-me.md')
        with open(manifest, 'w') as fh:
            json.dump(data, fh)
        outside = os.path.join(self.claude, 'keep-me.md')
        with open(outside, 'w') as fh:
            fh.write('mine\n')
        out = self.ok('--sync', '--archive-removed')
        self.assertTrue(os.path.isfile(outside), 'a file outside agents/ was archived')
        self.assertIn('refused entry', out.stdout)


if __name__ == '__main__':
    unittest.main()
