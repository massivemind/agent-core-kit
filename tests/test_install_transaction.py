"""install.sh is one transaction: it validates everything (nested settings shapes included) before changing anything,
and a step that fails later (the plugin, the git hook, the final check) puts back every change and exits non-zero.
It never says "Installed." with a control missing. Each case runs in a sandbox HOME (test_install.Sandbox)."""
import json
import os
import stat
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_install import Sandbox, read, snapshot, write  # noqa: E402


class Validation(Sandbox):
    def test_nested_settings_shapes_stop_the_install_before_any_change(self):
        for bad in ({'permissions': []}, {'permissions': {'deny': 'Bash(rm *)'}}, {'hooks': {'PreToolUse': 'x'}},
                    {'hooks': {'PreToolUse': [{'hooks': 'echo'}]}}, {'env': ['A=1']}):
            write(os.path.join(self.claude, 'settings.json'), json.dumps(bad))
            before = snapshot(self.home)
            out = self.install()
            self.assertNotEqual(out.returncode, 0, bad)
            self.assertNotIn('Installed.', out.stdout, bad)
            self.assertEqual(snapshot(self.home), before, bad)
            self.assertFalse(os.path.exists(os.path.join(self.claude, 'hooks', 'agent-core')), bad)

    def test_a_codex_hooks_file_of_the_wrong_shape_stops_the_install(self):
        write(os.path.join(self.codex, 'hooks.json'), json.dumps({'hooks': {'Stop': {'not': 'a list'}}}))
        before = snapshot(self.home)
        out = self.install()
        self.assertNotEqual(out.returncode, 0)
        self.assertEqual(snapshot(self.home), before)


class Rollback(Sandbox):
    def failing_claude(self):
        """A claude CLI on PATH whose every plugin command fails."""
        bindir = os.path.join(self.tmp, 'fake-bin')
        os.makedirs(bindir)
        with open(os.path.join(bindir, 'claude'), 'w') as fh:
            fh.write('#!/bin/sh\necho "plugin store unavailable" >&2\nexit 1\n')
        os.chmod(os.path.join(bindir, 'claude'), 0o755)
        return bindir + os.pathsep + self.path

    def test_a_failed_step_after_copying_puts_everything_back(self):
        before = snapshot(self.home)
        out = self.install(PATH=self.failing_claude())
        self.assertNotEqual(out.returncode, 0, out.stdout)
        self.assertNotIn('Installed.', out.stdout)
        self.assertIn('rolled back', out.stderr)
        self.assertEqual(snapshot(self.home), before)
        self.assertEqual(read(os.path.join(self.claude, 'CLAUDE.md')), 'my own global rules\n')
        for rel in (('hooks', 'agent-core'), ('skills', 'handoff'), ('agents', 'reviewer.md')):
            self.assertFalse(os.path.exists(os.path.join(self.claude, *rel)), rel)
        self.assertFalse(os.path.exists(os.path.join(self.codex, 'AGENTS.md')))
        self.assertEqual([d for d in os.listdir(os.path.join(self.local, 'backups')) if d.startswith('.journal')], [])

    def test_a_failed_sync_puts_the_previous_install_back(self):
        repo = os.path.join(self.tmp, 'projects', 'app')
        os.makedirs(repo)
        subprocess.run(['git', 'init', '-q', repo], check=True, env=self.env())
        self.ok()
        self.configure(projects_root=os.path.join(self.tmp, 'projects'), protected_dirs=['lake-data'])
        hooks = os.path.join(repo, '.git', 'hooks')
        os.chmod(hooks, stat.S_IRUSR | stat.S_IXUSR)
        self.addCleanup(os.chmod, hooks, stat.S_IRWXU)
        before = snapshot(self.home)
        out = self.install('--sync')
        self.assertNotEqual(out.returncode, 0, out.stdout)
        self.assertNotIn('Synced.', out.stdout)
        self.assertEqual(snapshot(self.home), before, 'the new deny rules and files are taken back out')
        self.assertNotIn('Edit(**/lake-data/**)', self.settings()['permissions']['deny'])

    def test_a_successful_install_leaves_no_journal(self):
        out = self.ok()
        self.assertIn('Installed.', out.stdout)
        self.assertEqual([d for d in os.listdir(os.path.join(self.local, 'backups')) if d.startswith('.journal')], [])


if __name__ == '__main__':
    unittest.main()
