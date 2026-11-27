"""install.sh --update runs only a release tag or a full commit id the user confirms, after showing the diff of every
managed file; a branch (a moving ref) is refused. The update records a version snapshot, its sync backs up every
installed file it replaces, and install.sh --rollback goes back to the previous version. Sandbox HOME, a throwaway
kit repo and a local bare origin: nothing touches the network or the real kit."""
import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_install import Sandbox, read  # noqa: E402

SKILL = os.path.join('skills', 'handoff', 'SKILL.md')
IDENTITY = {'GIT_AUTHOR_NAME': 'Kit Test', 'GIT_AUTHOR_EMAIL': 'kit@example.invalid',
            'GIT_COMMITTER_NAME': 'Kit Test', 'GIT_COMMITTER_EMAIL': 'kit@example.invalid'}


class Update(Sandbox):
    def install(self, *args, **extra):
        """No terminal on stdin, so an unconfirmed update can never wait at the prompt."""
        return subprocess.run(['bash', os.path.join(self.kit, 'install.sh')] + list(args), capture_output=True,
                              text=True, env=self.env(**extra), cwd=self.tmp, timeout=300, stdin=subprocess.DEVNULL)

    def git(self, cwd, *args):
        out = subprocess.run(['git', '-C', cwd, '-c', 'commit.gpgsign=false', '-c', 'tag.gpgsign=false'] + list(args),
                             capture_output=True, text=True, env=self.env(**IDENTITY), timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.strip()

    def setUp(self):
        super().setUp()
        with open(os.path.join(self.kit, '.gitignore'), 'w') as fh:
            fh.write('/local/\n/build/\n__pycache__/\n')
        self.git(self.kit, 'init', '-q', '-b', 'main')
        self.git(self.kit, 'add', '--', '.')
        self.git(self.kit, 'commit', '-q', '-m', 'v1')
        self.git(self.kit, 'tag', 'v1')
        self.v1 = self.git(self.kit, 'rev-parse', 'HEAD')
        self.origin = os.path.join(self.tmp, 'origin.git')
        self.git(self.tmp, 'clone', '-q', '--bare', self.kit, self.origin)
        self.git(self.kit, 'remote', 'add', 'origin', self.origin)
        upstream = os.path.join(self.tmp, 'upstream')
        self.git(self.tmp, 'clone', '-q', self.origin, upstream)
        with open(os.path.join(upstream, SKILL), 'a') as fh:
            fh.write('\nA line that only v2 has.\n')
        self.git(upstream, 'commit', '-q', '-am', 'v2')
        self.git(upstream, 'tag', 'v2')
        self.v2 = self.git(upstream, 'rev-parse', 'HEAD')
        self.git(upstream, 'push', '-q', 'origin', 'main', 'v2')
        self.ok()
        self.installed = os.path.join(self.claude, SKILL)

    def test_a_branch_is_refused(self):
        out = self.install('--update', 'main')
        self.assertNotEqual(out.returncode, 0)
        self.assertIn('branch', out.stdout + out.stderr)
        self.assertEqual(self.git(self.kit, 'rev-parse', 'HEAD'), self.v1)

    def test_an_unconfirmed_update_shows_the_diff_and_changes_nothing(self):
        out = self.install('--update', 'v2')
        self.assertNotEqual(out.returncode, 0)
        self.assertIn(SKILL, out.stdout)
        self.assertIn('+A line that only v2 has.', out.stdout)
        self.assertIn('--confirm ' + self.v2, out.stdout)
        self.assertEqual(self.git(self.kit, 'rev-parse', 'HEAD'), self.v1)
        self.assertNotIn('only v2', read(self.installed))
        out = self.install('--update', 'v2', '--confirm', self.v1)
        self.assertNotEqual(out.returncode, 0, 'a confirmation must name the exact commit')
        self.assertEqual(self.git(self.kit, 'rev-parse', 'HEAD'), self.v1)

    def test_a_confirmed_update_installs_snapshots_and_rolls_back(self):
        out = self.install('--update', 'v2', '--confirm', self.v2)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(self.git(self.kit, 'rev-parse', 'HEAD'), self.v2)
        self.assertIn('only v2', read(self.installed))
        versions = json.loads(read(os.path.join(self.local, 'versions.json')))
        self.assertEqual((versions[-1]['from'], versions[-1]['to']), (self.v1, self.v2))
        (snap,) = [b for b in self.backups() if b.endswith('-update')]
        self.assertNotIn('only v2', read(os.path.join(self.local, 'backups', snap, 'claude', SKILL)),
                         'the update backed up the installed v1 copy it replaced')
        out = self.install('--rollback')
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(self.git(self.kit, 'rev-parse', 'HEAD'), self.v1)
        self.assertNotIn('only v2', read(self.installed))

    def test_the_readme_documents_the_verified_update(self):
        text = read(os.path.join(self.kit, 'README.md'))
        updating = text.split('## Updating', 1)[1].split('\n## ', 1)[0]
        self.assertIn('--update', updating)
        self.assertIn('--rollback', updating)
        self.assertNotIn('git pull', updating)


if __name__ == '__main__':
    unittest.main()
