"""protected_dirs cover every file-writing tool: deny rules for Edit, Write, MultiEdit and NotebookEdit, and a per-call
check in budget.py (Claude's file tools) and codex_hook.py pre-patch (Codex's apply_patch, deletes and moves
included) that resolves symlinks."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import BIN, CORE, HOOKS, env_for, make_local, run_hook  # noqa: E402

sys.path.insert(0, BIN)
import build  # noqa: E402


def budget(tool, tool_input, cwd, local):
    out = run_hook('budget.py', {'tool_name': tool, 'tool_input': tool_input, 'cwd': cwd}, local=local)
    return out and out['hookSpecificOutput']['permissionDecision']


def patch(body, cwd, local):
    out = subprocess.run([sys.executable, os.path.join(HOOKS, 'codex_hook.py'), 'pre-patch'], input=json.dumps(
        {'hook_event_name': 'PreToolUse', 'tool_name': 'apply_patch', 'cwd': cwd,
         'tool_input': {'command': '*** Begin Patch\n' + body + '\n*** End Patch'}}),
        capture_output=True, text=True, env=env_for(local), timeout=30)
    return json.loads(out.stdout)['hookSpecificOutput']['permissionDecision'] if out.stdout.strip() else None


class DenyRules(unittest.TestCase):
    def test_every_file_writing_tool_gets_a_rule_for_every_protected_dir(self):
        rules = build.protected_rules(['lake-data', '~/vault-data', '/srv/raw-data'])
        for tool in ('Edit', 'Write', 'MultiEdit', 'NotebookEdit'):
            for spec in ('**/lake-data/**', '~/vault-data/**', '//srv/raw-data/**'):
                self.assertIn('%s(%s)' % (tool, spec), rules)

    def test_the_file_tool_hook_matches_notebook_edits(self):
        with open(os.path.join(CORE, 'claude', 'settings.json')) as fh:
            matchers = [e['matcher'] for e in json.load(fh)['hooks']['PreToolUse']]
        budget_matcher = next(m for m in matchers if 'Write' in m)
        self.assertIn('NotebookEdit', budget_matcher.split('|'))


class Folders(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='akit-prot-')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.vault = os.path.join(self.tmp, 'vault')
        os.makedirs(os.path.join(self.tmp, 'repo', 'lake-data'))
        os.makedirs(self.vault)
        self.repo = os.path.join(self.tmp, 'repo')
        self.local = make_local({'protected_dirs': ['lake-data', self.vault]})


class FileTools(Folders):
    def test_write_edit_multiedit_and_notebook_edit_into_a_protected_dir_are_denied(self):
        target = os.path.join(self.repo, 'lake-data', 'rows.csv')
        self.assertEqual(budget('Write', {'file_path': target, 'content': 'x\n'}, self.repo, self.local), 'deny')
        self.assertEqual(budget('Edit', {'file_path': target, 'old_string': 'a', 'new_string': 'b'}, self.repo,
                                self.local), 'deny')
        self.assertEqual(budget('MultiEdit', {'file_path': target, 'edits': []}, self.repo, self.local), 'deny')
        self.assertEqual(budget('NotebookEdit', {'notebook_path': os.path.join(self.vault, 'n.ipynb'),
                                                 'new_source': 'x'}, self.repo, self.local), 'deny')

    def test_a_symlink_into_a_protected_dir_is_denied(self):
        link = os.path.join(self.repo, 'innocent')
        os.symlink(self.vault, link)
        self.assertEqual(budget('Write', {'file_path': os.path.join(link, 'x.txt'), 'content': 'x'}, self.repo,
                                self.local), 'deny')

    def test_writes_elsewhere_still_pass(self):
        self.assertIsNone(budget('Write', {'file_path': os.path.join(self.repo, 'src.py'), 'content': 'x\n'},
                                 self.repo, self.local))


class CodexPatches(Folders):
    def test_add_update_delete_and_move_in_a_protected_dir_are_denied(self):
        with open(os.path.join(self.repo, 'lake-data', 'rows.csv'), 'w') as fh:
            fh.write('a\n')
        for body in ('*** Add File: lake-data/new.csv\n+x',
                     '*** Update File: lake-data/rows.csv\n@@\n-a\n+b',
                     '*** Delete File: lake-data/rows.csv',
                     '*** Update File: lake-data/rows.csv\n*** Move to: elsewhere.csv\n@@\n-a\n+a',
                     '*** Update File: src.py\n*** Move to: %s\n@@\n+x' % os.path.join(self.vault, 'src.py'),
                     '*** Add File: src.py\n+x\n*** Add File: %s\n+y' % os.path.join(self.vault, 'b.txt')):
            self.assertEqual(patch(body, self.repo, self.local), 'deny', body)

    def test_patches_elsewhere_still_pass(self):
        self.assertIsNone(patch('*** Add File: src.py\n+x', self.repo, self.local))
        with open(os.path.join(self.repo, 'old.py'), 'w') as fh:
            fh.write('a\n')
        self.assertIsNone(patch('*** Delete File: old.py', self.repo, self.local))


if __name__ == '__main__':
    unittest.main()
