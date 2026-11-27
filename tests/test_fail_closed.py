"""The guards fail closed and the advisory hooks fail open: unreadable hook input denies, the Claude Code guard commands
carry no `|| true` and turn a crashed guard into a block (exit 2), and the Codex adapter denies when a guard script
fails without a decision. capture, session start and stop stay fail-open."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import CORE, HOOKS, env_for  # noqa: E402

GUARDS = ('guard.py', 'budget.py')
ADVISORY = ('capture.py', 'session_start.py', 'stop_steps.py')


def raw(script, text, mode=None, hooks=HOOKS):
    argv = [sys.executable, os.path.join(hooks, script)] + ([mode] if mode else [])
    return subprocess.run(argv, input=text, capture_output=True, text=True, env=env_for(), timeout=30)


def decision(out):
    return json.loads(out.stdout)['hookSpecificOutput']['permissionDecision'] if out.stdout.strip() else None


def hook_commands():
    with open(os.path.join(CORE, 'claude', 'settings.json')) as fh:
        hooks = json.load(fh)['hooks']
    return [h['command'] for entries in hooks.values() for e in entries for h in e['hooks']]


class MalformedInput(unittest.TestCase):
    def test_guard_and_file_tool_guard_deny_input_that_is_not_json(self):
        for script in GUARDS:
            for text in ('not json', '{"tool_name": "Bash", "tool_input": {"command": "rm -rf ~/x"', ''):
                out = raw(script, text)
                self.assertEqual(decision(out), 'deny', (script, text))
                self.assertIn('not valid JSON', out.stdout)

    def test_codex_guard_modes_deny_input_that_is_not_json(self):
        for mode in ('pre-bash', 'pre-patch'):
            self.assertEqual(decision(raw('codex_hook.py', 'not json', mode)), 'deny', mode)

    def test_codex_guard_modes_deny_when_the_adapter_itself_fails(self):
        for mode in ('pre-bash', 'pre-patch'):
            out = raw('codex_hook.py', json.dumps({'tool_name': 'apply_patch' if mode == 'pre-patch' else 'Bash',
                                                   'tool_input': ['not', 'an', 'object'], 'cwd': CORE}), mode)
            self.assertEqual(decision(out), 'deny', mode)

    def test_advisory_codex_modes_stay_quiet(self):
        for mode in ('stop', 'session-start', 'prompt'):
            out = raw('codex_hook.py', 'not json', mode)
            self.assertEqual((out.returncode, out.stdout), (0, ''), mode)


class Launchers(unittest.TestCase):
    def test_guard_commands_have_no_or_true_and_block_when_the_script_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            broken = os.path.join(tmp, 'broken.py')
            with open(broken, 'w') as fh:
                fh.write('import sys\nsys.exit(1)\n')
            for script in GUARDS:
                cmd = next(c for c in hook_commands() if c.split()[1].endswith('/' + script))
                self.assertNotIn('|| true', cmd, script)
                out = subprocess.run(['sh', '-c', cmd.replace('~/.claude/hooks/agent-core/' + script, broken)],
                                     input='{}', capture_output=True, text=True, timeout=20)
                self.assertEqual(out.returncode, 2, (script, cmd))
                self.assertIn('denied', out.stderr)

    def test_advisory_commands_stay_fail_open(self):
        for script in ADVISORY:
            cmds = [c for c in hook_commands() if c.split()[1].endswith('/' + script)]
            self.assertTrue(cmds, script)
            self.assertTrue(all(c.endswith('|| true') for c in cmds), script)


class CrashedGuardScript(unittest.TestCase):
    """A copy of the hooks folder whose guard.py and budget.py die without printing a decision."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='akit-crash-')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.hooks = os.path.join(self.tmp, 'hooks')
        shutil.copytree(HOOKS, self.hooks, ignore=shutil.ignore_patterns('__pycache__'))
        for script in GUARDS:
            with open(os.path.join(self.hooks, script), 'w') as fh:
                fh.write('import sys\nsys.exit(1)\n')

    def test_codex_pre_bash_denies_when_the_guard_crashes(self):
        out = raw('codex_hook.py', json.dumps({'tool_name': 'Bash', 'tool_input': {'command': 'ls'}, 'cwd': self.tmp}),
                  'pre-bash', self.hooks)
        self.assertEqual(decision(out), 'deny')

    def test_codex_pre_patch_denies_when_the_budget_check_crashes(self):
        out = raw('codex_hook.py', json.dumps({'tool_name': 'apply_patch', 'cwd': self.tmp, 'tool_input': {
            'command': '*** Begin Patch\n*** Add File: a.py\n+x = 1\n*** End Patch'}}), 'pre-patch', self.hooks)
        self.assertEqual(decision(out), 'deny')


if __name__ == '__main__':
    unittest.main()
