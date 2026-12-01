"""protected_dirs (and every other list-valued setting) given as one string means a one-item list for every reader:
common.config() wraps it, so the shell guard, the file-tool guard, the Codex patch guard and the generated deny rules
all protect that one folder, and none of them walks the string character by character."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import BIN, CORE, HOOKS, env_for, make_local, run_hook  # noqa: E402


def decision(out):
    return out['hookSpecificOutput']['permissionDecision'] if out else None


class OneString(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='akit-shape-')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        # letters that are no component of a temp path, so a per-letter reading cannot deny by accident
        for d in ('zqxw', 'z', 'q'):
            os.makedirs(os.path.join(self.tmp, d))
        self.local = make_local({'protected_dirs': 'zqxw', 'gated_models': 'fable',
                                 'auto_mode_environment': 'one line'})
        self.addCleanup(shutil.rmtree, self.local, True)

    def config(self):
        code = ('import json, sys; sys.path.insert(0, %r); import common; c = common.config(); '
                'print(json.dumps([c["protected_dirs"], c["gated_models"], c["auto_mode_environment"]]))' % HOOKS)
        out = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, env=env_for(self.local),
                             timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def write(self, rel):
        return decision(run_hook('budget.py', {'tool_name': 'Write', 'cwd': self.tmp,
                                               'tool_input': {'file_path': rel, 'content': 'x\n'}}, local=self.local))

    def patch(self, rel):
        body = '*** Begin Patch\n*** Add File: %s\n+hi\n*** End Patch\n' % rel
        out = subprocess.run([sys.executable, os.path.join(HOOKS, 'codex_hook.py'), 'pre-patch'], input=json.dumps(
            {'tool_name': 'apply_patch', 'tool_input': {'command': body}, 'cwd': self.tmp}), capture_output=True,
            text=True, env=env_for(self.local), timeout=30)
        return decision(json.loads(out.stdout)) if out.stdout.strip() else None

    def test_config_reads_one_string_as_a_one_item_list(self):
        self.assertEqual(self.config(), [['zqxw'], ['fable'], ['one line']])

    def test_the_file_tool_guard_protects_the_named_folder(self):
        self.assertEqual(self.write('zqxw/x.txt'), 'deny')

    def test_the_codex_patch_guard_protects_the_named_folder(self):
        self.assertEqual(self.patch('zqxw/x.txt'), 'deny')

    def test_a_folder_named_by_one_letter_of_the_string_is_not_protected(self):
        self.assertIsNone(self.write('z/x.txt'))
        self.assertIsNone(self.write('q/x.txt'))
        self.assertIsNone(self.patch('z/x.txt'))

    def test_the_shell_guard_and_the_deny_rules_agree(self):
        out = run_hook('guard.py', {'tool_name': 'Bash', 'tool_input': {'command': 'rm zqxw/x.txt'},
                                    'cwd': self.tmp}, local=self.local)
        self.assertEqual(decision(out), 'deny')
        code = ('import json, sys; sys.path.insert(0, %r); import build, common; '
                'print(json.dumps(build.protected_rules(common.config()["protected_dirs"])))' % BIN)
        out = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, env=env_for(self.local),
                             cwd=CORE, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        rules = json.loads(out.stdout)
        self.assertIn('Write(**/zqxw/**)', rules)
        self.assertEqual(len(rules), 4, rules)


if __name__ == '__main__':
    unittest.main()
