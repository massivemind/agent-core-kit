"""The LOW findings of the review of the audit fixes, one class each:
SQL split over two fields of a SQL tool's input is judged joined, as before; the Codex adapter stops a slow guard before
Codex's own hook timeout and denies; a rollback over a read-only folder whose files never changed reports that and
clears its journal; a manifest entry that is not a plain name is refused by --archive-removed; an update refuses a
commit no origin branch or tag contains, says why a fetch or a moved tag stops it, and a versions row without "from"
stops a rollback cleanly (those two classes are in test_removed_managed.py and test_update.py); .notice_state.json and the scratch run log are 0600 whatever the umask; the fail-closed
messages name the way out; CI runs once per pull-request push; the unverified setup-python pin says so."""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import BIN, CORE, HOOKS, LOCAL, env_for, make_local, run_hook  # noqa: E402

os.environ['AGENT_CORE_DIR'] = CORE
os.environ['AGENT_CORE_LOCAL'] = LOCAL
sys.path.insert(0, HOOKS)
sys.path.insert(0, BIN)
import common  # noqa: E402

D, T = 'DR' + 'OP', 'TA' + 'BLE'


def decision(out):
    return out['hookSpecificOutput']['permissionDecision'] if out else None


def read(path):
    with open(path, encoding='utf-8') as fh:
        return fh.read()


class SqlFields(unittest.TestCase):
    def test_a_statement_split_over_two_fields_is_denied(self):
        out = run_hook('guard.py', {'tool_name': 'mcp__db__execute_sql', 'cwd': CORE,
                                    'tool_input': {'query': D, 'sql': T + ' users'}})
        self.assertEqual(decision(out), 'deny')
        out = run_hook('guard.py', {'tool_name': 'mcp__db__execute_sql', 'cwd': CORE,
                                    'tool_input': {'query': 'select 1', 'sql': 'from users'}})
        self.assertIsNone(decision(out))


class AdapterTimeout(unittest.TestCase):
    def test_the_adapter_limit_sits_between_the_guard_budget_and_codex_hook_timeout(self):
        import build
        import guard
        hooks = build.codex_hooks()
        given = {h['command'].split()[-1]: h['timeout'] for entries in hooks.values() for e in entries
                 for h in e['hooks']}
        for mode in ('pre-bash', 'pre-patch'):
            adapter = common.CODEX_HOOK_TIMEOUTS[mode] - common.CODEX_ADAPTER_MARGIN
            self.assertLess(adapter, given[mode], mode)
            self.assertGreater(adapter, guard.ANALYSIS_BUDGET, mode)

    def test_the_patch_deadline_counts_from_the_hook_start_not_the_import(self):
        import codex_hook
        from unittest import mock
        body = '*** Begin Patch\n*** Add File: src/a.py\n+x = 1\n*** End Patch'
        data = {'tool_name': 'apply_patch', 'cwd': tempfile.gettempdir(), 'tool_input': {'command': body}}
        with mock.patch.object(codex_hook, 'STARTED', None):  # imported long ago, called now: a full budget
            self.assertEqual(codex_hook.pre_patch(data), '')
        with mock.patch.object(codex_hook, 'STARTED', time.monotonic() - 60):  # a hook started a minute ago
            self.assertEqual(decision(json.loads(codex_hook.pre_patch(data))), 'deny')

    def test_a_guard_that_hangs_is_denied_before_codex_would_kill_the_adapter(self):
        tmp = tempfile.mkdtemp(prefix='akit-slow-')
        self.addCleanup(shutil.rmtree, tmp, True)
        for name in os.listdir(HOOKS):
            if name.endswith('.py'):
                shutil.copy(os.path.join(HOOKS, name), tmp)
        with open(os.path.join(tmp, 'guard.py'), 'w') as fh:
            fh.write('import time\ntime.sleep(60)\n')
        started = time.monotonic()
        out = subprocess.run([sys.executable, os.path.join(tmp, 'codex_hook.py'), 'pre-bash'], input=json.dumps(
            {'tool_name': 'Bash', 'tool_input': {'command': 'ls'}, 'cwd': tmp}), capture_output=True, text=True,
            env=env_for(), timeout=60)
        elapsed = time.monotonic() - started
        self.assertEqual(decision(json.loads(out.stdout)) if out.stdout.strip() else None, 'deny')
        self.assertLess(elapsed, 10, 'Codex kills a hook at 10 s and does not read that as a deny')


class Rollback(unittest.TestCase):
    @unittest.skipIf(os.geteuid() == 0, 'root writes into a read-only folder anyway')
    def test_a_read_only_folder_that_never_changed_rolls_back_cleanly(self):
        tmp = tempfile.mkdtemp(prefix='akit-ro-')
        self.addCleanup(shutil.rmtree, tmp, True)
        folder, jdir = os.path.join(tmp, 'settings'), os.path.join(tmp, 'journal')
        os.makedirs(folder)
        os.makedirs(jdir)
        with open(os.path.join(folder, 'a.json'), 'w') as fh:
            fh.write('{}\n')
        local = make_local()
        self.addCleanup(shutil.rmtree, local, True)
        env = env_for(local, HOME=tmp, AGENT_CORE_JOURNAL=jdir)
        code = 'import sys; sys.path.insert(0, %r); import common; common.journal_before(sys.argv[1])' % HOOKS
        subprocess.run([sys.executable, '-c', code, os.path.join(folder, 'a.json')], env=env, check=True, timeout=30)
        os.chmod(folder, 0o555)
        self.addCleanup(os.chmod, folder, 0o755)
        env.pop('AGENT_CORE_JOURNAL')
        out = subprocess.run([sys.executable, os.path.join(BIN, 'build.py'), '--rollback', jdir], env=env,
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn('already as they were', out.stderr)
        self.assertNotIn('could not', out.stderr)
        self.assertFalse(os.path.exists(jdir), 'the journal is cleared when nothing differs')


class PrivateFiles(unittest.TestCase):
    def under_umask_0(self, code, local, home):
        full = 'import os, sys; os.umask(0); sys.path.insert(0, %r); sys.path.insert(0, %r)\n' % (HOOKS, BIN) + code
        return subprocess.run([sys.executable, '-c', full], input='{}', capture_output=True, text=True, timeout=60,
                              env=env_for(local, HOME=home))

    def test_the_notice_state_and_the_scratch_run_log_are_private(self):
        tmp = tempfile.mkdtemp(prefix='akit-umask-')
        self.addCleanup(shutil.rmtree, tmp, True)
        local = make_local(rulebook=False)  # no rulebook: session_start has a notice to remember
        self.addCleanup(shutil.rmtree, local, True)
        out = self.under_umask_0('import session_start; session_start.main()', local, tmp)
        self.assertEqual(out.returncode, 0, out.stderr)
        out = self.under_umask_0('import codex_scratch; codex_scratch.log_run("x rc=0 /scratch")', local, tmp)
        self.assertEqual(out.returncode, 0, out.stderr)
        learn = os.path.join(local, 'learning')
        for name in ('.notice_state.json', 'codex-scratch-runs.log'):
            path = os.path.join(learn, name)
            self.assertTrue(os.path.isfile(path), name)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600, name)
        self.assertEqual(stat.S_IMODE(os.stat(learn).st_mode), 0o700)


class Messages(unittest.TestCase):
    def test_the_fail_closed_messages_name_the_way_out(self):
        settings = json.loads(read(os.path.join(CORE, 'claude', 'settings.json')))
        commands = [h['command'] for e in settings['hooks']['PreToolUse'] for h in e['hooks']]
        for script in ('guard.py', 'budget.py'):
            cmd = next(c for c in commands if '/' + script in c)
            self.assertIn('install.sh --uninstall', cmd, script)
        self.assertIn('install.sh --uninstall', read(os.path.join(HOOKS, 'codex_hook.py')))


class Workflow(unittest.TestCase):
    def setUp(self):
        self.text = read(os.path.join(CORE, '.github', 'workflows', 'ci.yml'))

    def test_a_pull_request_push_runs_the_suite_once(self):
        on = self.text.split('\non:\n', 1)[1].split('\n\n', 1)[0]
        push = on.split('push:', 1)[1].split('pull_request:', 1)[0]
        self.assertIn('branches: [main]', push, 'a push to a PR branch would run the matrix a second time')

    def test_the_unverified_setup_python_pin_says_so(self):
        lines = self.text.splitlines()
        at = next(i for i, l in enumerate(lines) if 'actions/setup-python@' in l)
        self.assertIn('UNVERIFIED', '\n'.join(lines[max(0, at - 3):at + 1]))


if __name__ == '__main__':
    unittest.main()
