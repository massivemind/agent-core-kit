"""Hook input is bounded before it is parsed (an oversized payload is denied by the guards and ignored by the advisory
hooks), and a Codex patch is checked in one pass instead of one subprocess per file."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import HOOKS, env_for  # noqa: E402

sys.path.insert(0, HOOKS)
import codex_hook  # noqa: E402

BIG = 20 * 1024 * 1024  # past every hook's input bound


def raw(script, text, *args):
    return subprocess.run([sys.executable, os.path.join(HOOKS, script)] + list(args), input=text, capture_output=True,
                          text=True, env=env_for(), timeout=60)


def decision(out):
    return json.loads(out.stdout)['hookSpecificOutput'] if out.stdout.strip() else None


class InputBound(unittest.TestCase):
    def test_an_oversized_payload_is_denied_by_the_guards_before_parsing(self):
        big_write = json.dumps({'tool_name': 'Write', 'cwd': '/tmp',
                                'tool_input': {'file_path': '/tmp/out.txt', 'content': 'x' * BIG}})
        big_bash = json.dumps({'tool_name': 'Bash', 'cwd': '/tmp', 'tool_input': {'command': 'echo ' + 'x' * BIG}})
        big_patch = json.dumps({'tool_name': 'apply_patch', 'cwd': '/tmp', 'tool_input': {
            'command': '*** Begin Patch\n*** Add File: a.txt\n+' + 'x' * BIG + '\n*** End Patch'}})
        for script, text, args in (('budget.py', big_write, ()), ('guard.py', big_bash, ()),
                                   ('codex_hook.py', big_patch, ('pre-patch',)), ('codex_hook.py', big_bash, ('pre-bash',))):
            out = raw(script, text, *args)
            got = decision(out)
            self.assertEqual(got and got['permissionDecision'], 'deny', (script, args))
            self.assertIn('too large', got['permissionDecisionReason'], (script, args))

    def test_advisory_hooks_ignore_an_oversized_payload(self):
        text = json.dumps({'hook_event_name': 'UserPromptSubmit', 'prompt': 'No, wrong. ' + 'x' * BIG})
        for script, args in (('capture.py', ()), ('codex_hook.py', ('prompt',)), ('stop_steps.py', ())):
            out = raw(script, text, *args)
            self.assertEqual((out.returncode, out.stdout), (0, ''), script)


class BatchedPatch(unittest.TestCase):
    def test_a_many_file_patch_spawns_no_process_per_file(self):
        repo = tempfile.mkdtemp(prefix='akit-batch-')
        body = ''.join('*** Add File: src/m%d.py\n+x = %d\n' % (i, i) for i in range(40))
        data = {'tool_name': 'apply_patch', 'cwd': repo,
                'tool_input': {'command': '*** Begin Patch\n' + body + '*** End Patch'}}
        done = subprocess.CompletedProcess([], 0, '', '')
        with mock.patch.object(codex_hook.subprocess, 'run', return_value=done) as run:
            self.assertEqual(codex_hook.pre_patch(data), '')
        self.assertLessEqual(run.call_count, 1)

    def test_one_bad_file_in_a_large_patch_is_still_denied(self):
        repo = tempfile.mkdtemp(prefix='akit-batch-')
        body = ''.join('*** Add File: src/m%d.py\n+x = %d\n' % (i, i) for i in range(30))
        body += '*** Add File: AGENTS.md\n' + ''.join('+line %d\n' % i for i in range(200))
        out = raw('codex_hook.py', json.dumps({'tool_name': 'apply_patch', 'cwd': repo, 'tool_input': {
            'command': '*** Begin Patch\n' + body + '*** End Patch'}}), 'pre-patch')
        self.assertEqual(decision(out)['permissionDecision'], 'deny')


if __name__ == '__main__':
    unittest.main()
