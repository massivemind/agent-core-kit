"""A local/config.json that exists but cannot be read (not valid JSON, not a JSON object, no read permission) no
longer falls back to the defaults for the guards: guard.py, budget.py and the Codex pre-bash and pre-patch modes deny
with one line naming the file, because without it they cannot tell which folders and models it protects. A repair of
that file through the file tools is the one write let through. The advisory hooks keep the defaults, and a missing
config.json still means the defaults."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import HOOKS, env_for, make_local, run_hook  # noqa: E402


def decision(out):
    return out['hookSpecificOutput']['permissionDecision'] if out else None


def reason(out):
    return out['hookSpecificOutput'].get('permissionDecisionReason', '') if out else ''


class BrokenConfig(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='akit-badcfg-')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        os.makedirs(os.path.join(self.tmp, 'lake-data'))
        os.makedirs(os.path.join(self.tmp, 'plain'))
        self.local = make_local({'protected_dirs': ['lake-data']})
        self.addCleanup(shutil.rmtree, self.local, True)
        self.cfg = os.path.join(self.local, 'config.json')

    def breaks(self, how):
        if how == 'truncated':
            with open(self.cfg, 'w') as fh:
                fh.write('{"protected_dirs": ["lake-data"],')
        elif how == 'list':
            with open(self.cfg, 'w') as fh:
                json.dump(['lake-data'], fh)
        elif how == 'unreadable':
            os.chmod(self.cfg, 0)
            self.addCleanup(os.chmod, self.cfg, 0o600)

    def write(self, path):
        return run_hook('budget.py', {'tool_name': 'Write', 'cwd': self.tmp,
                                      'tool_input': {'file_path': path, 'content': 'x\n'}}, local=self.local)

    def bash(self, command):
        return run_hook('guard.py', {'tool_name': 'Bash', 'tool_input': {'command': command}, 'cwd': self.tmp},
                        local=self.local)

    def codex(self, mode, payload):
        out = subprocess.run([sys.executable, os.path.join(HOOKS, 'codex_hook.py'), mode], input=json.dumps(payload),
                             capture_output=True, text=True, env=env_for(self.local), timeout=30)
        return json.loads(out.stdout) if out.stdout.strip() else None

    def forms(self):
        forms = ['truncated', 'list']
        if os.geteuid() != 0:  # root reads a 0000 file anyway
            forms.append('unreadable')
        return forms

    def test_the_file_tool_guard_denies_and_names_the_file(self):
        for how in self.forms():
            with self.subTest(how):
                self.setUp()
                self.breaks(how)
                for path in ('lake-data/x.txt', 'plain/x.txt'):
                    out = self.write(path)
                    self.assertEqual(decision(out), 'deny', (how, path))
                    self.assertIn(self.cfg, reason(out))
                    self.assertNotIn('\n', reason(out))

    def test_the_shell_guard_denies(self):
        for how in self.forms():
            with self.subTest(how):
                self.setUp()
                self.breaks(how)
                for command in ('rm lake-data/x.txt', 'ls'):
                    out = self.bash(command)
                    self.assertEqual(decision(out), 'deny', (how, command))
                    self.assertIn('config.json', reason(out))

    def test_agent_and_sql_calls_are_denied(self):
        self.breaks('truncated')
        agent = run_hook('guard.py', {'tool_name': 'Agent', 'tool_input': {'subagent_type': 'x', 'model': 'sonnet'},
                                      'cwd': self.tmp}, local=self.local)
        self.assertEqual(decision(agent), 'deny')
        sql = run_hook('guard.py', {'tool_name': 'mcp__db__execute_sql', 'tool_input': {'query': 'select 1'},
                                    'cwd': self.tmp}, local=self.local)
        self.assertEqual(decision(sql), 'deny')

    def test_the_codex_guards_deny(self):
        self.breaks('truncated')
        body = '*** Begin Patch\n*** Add File: plain/n.txt\n+hi\n*** End Patch\n'
        out = self.codex('pre-patch', {'tool_name': 'apply_patch', 'tool_input': {'command': body}, 'cwd': self.tmp})
        self.assertEqual(decision(out), 'deny')
        self.assertIn('config.json', reason(out))
        out = self.codex('pre-bash', {'tool_name': 'Bash', 'tool_input': {'command': 'ls'}, 'cwd': self.tmp})
        self.assertEqual(decision(out), 'deny')

    def test_repairing_the_file_itself_is_let_through(self):
        self.breaks('truncated')
        self.assertIsNone(decision(self.write(self.cfg)))
        out = run_hook('budget.py', {'tool_name': 'Edit', 'cwd': self.tmp, 'tool_input': {
            'file_path': self.cfg, 'old_string': ',', 'new_string': '}'}}, local=self.local)
        self.assertIsNone(decision(out))

    def test_the_advisory_hooks_keep_the_defaults(self):
        self.breaks('truncated')
        for script in ('session_start.py', 'capture.py'):
            out = subprocess.run([sys.executable, os.path.join(HOOKS, script)], input=json.dumps(
                {'prompt': 'hello', 'cwd': self.tmp, 'session_id': 's'}), capture_output=True, text=True,
                env=env_for(self.local), timeout=30)
            self.assertEqual(out.returncode, 0, script)
            self.assertNotIn('"deny"', out.stdout, script)

    def test_a_missing_config_file_still_means_the_defaults(self):
        os.unlink(self.cfg)
        self.assertIsNone(decision(self.write('plain/x.txt')))
        self.assertIsNone(decision(self.bash('ls')))


if __name__ == '__main__':
    unittest.main()
