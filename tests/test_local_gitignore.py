"""An existing local/.gitignore is reconciled with the full list of sensitive paths: every missing pattern is appended,
once, and the user's own lines stay. The learning data, backups and install records are then ignored by git."""
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_install import Sandbox, read, write  # noqa: E402

REQUIRED = ('backups/', 'install-state.json', 'versions.json', 'learning/inbox/', 'learning/review/',
            'learning/.state.json', 'learning/.notice_state.json', 'learning/hook-errors.log',
            'learning/codex-scratch-runs.log')


class LocalGitignore(Sandbox):
    def test_an_old_gitignore_gets_every_missing_pattern_once(self):
        write(os.path.join(self.local, '.gitignore'), '# mine\nnotes/\ninstall-state.json\n')
        self.ok()
        self.ok('--sync')
        lines = read(os.path.join(self.local, '.gitignore')).splitlines()
        for pattern in REQUIRED:
            self.assertEqual(lines.count(pattern), 1, pattern)
        self.assertIn('notes/', lines)
        self.assertEqual(lines[0], '# mine')

    def test_the_sensitive_paths_are_ignored_by_git(self):
        write(os.path.join(self.local, '.gitignore'), 'install-state.json')  # no newline at the end
        self.ok()
        for rel in ('learning/inbox/2026-11.jsonl', 'learning/review/2026-11-27/bundle.md', 'backups/x/settings.json',
                    'learning/hook-errors.log', 'versions.json'):
            out = subprocess.run(['git', '-C', self.local, 'check-ignore', '-q', rel], env=self.env())
            self.assertEqual(out.returncode, 0, rel)


if __name__ == '__main__':
    unittest.main()
