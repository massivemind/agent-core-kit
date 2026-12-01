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

    def test_a_codex_patch_of_any_other_file_is_denied_while_the_config_is_broken(self):
        """Not only a patch into a protected folder: an unprotected delete, add or update is denied too, with the
        config line, because which folders are protected is unknown."""
        self.breaks('truncated')
        with open(os.path.join(self.tmp, 'plain', 'x.txt'), 'w') as fh:
            fh.write('one\n')
        for body in ('*** Begin Patch\n*** Delete File: plain/x.txt\n*** End Patch\n',
                     '*** Begin Patch\n*** Update File: plain/x.txt\n@@\n-one\n+uno\n*** End Patch\n',
                     '*** Begin Patch\n*** Add File: plain/y.txt\n+hi\n*** End Patch\n'):
            with self.subTest(body=body):
                out = self.codex('pre-patch', {'tool_name': 'apply_patch', 'tool_input': {'command': body},
                                               'cwd': self.tmp})
                self.assertEqual(decision(out), 'deny')
                self.assertIn(self.cfg, reason(out))
        repair = '*** Begin Patch\n*** Update File: %s\n@@\n-x\n+y\n*** End Patch\n' % self.cfg
        self.assertIsNone(decision(self.codex('pre-patch', {'tool_name': 'apply_patch', 'cwd': self.tmp,
                                                            'tool_input': {'command': repair}})))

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


# One wrong JSON shape per setting the kit reads; config.example.json and the suite's own config must pass.
WRONG = {
    'user_name': 5, 'projects_root': ['~/Code'], 'protected_dirs': {'lake-data': True}, 'protected_supabase': 5,
    'gated_models': {'fable': 1}, 'stop_hook': 'false', 'icloud_warning': 0, 'spend_limit_usd': '5',
    'permission_mode': None, 'auto_mode_environment': [['x']],
    'pr_gate': {'enabled': 'yes'}, 'pr_gate.branches': {'branches': {'main': 1}}, 'pr_gate.repos': {'repos': 5},
    'pr_gate.reviewers': {'reviewers': [None]}, 'pr_gate.trust_codex_bot': {'trust_codex_bot': 1},
    'pr_gate.allow_single_on_unavailable': {'allow_single_on_unavailable': 'true'},
    'pr_gate.test_commands': {'test_commands': {'acme/shop': 'make test'}},
    'routing': {'claude_week_limit_pct': 'soon'}, 'codex': {'models': {'worker': 5}},
    'codex.pin_memories_off': {'pin_memories_off': 'no'}, 'learning': {'retention_days': [90]},
}


def config_error_for(local):
    """common.config_error() for a local/ folder, read in a fresh process."""
    script = 'import sys; sys.path.insert(0, sys.argv[1]); import common; print(common.config_error() or "")'
    out = subprocess.run([sys.executable, '-c', script, HOOKS], capture_output=True, text=True, timeout=30,
                         env=env_for(local))
    return out.stdout.strip()


class WrongShapes(unittest.TestCase):
    """A setting of the wrong JSON type inside a valid object is a config error exactly like a truncated file: every
    protected write is denied and the line names the setting, the shape it needs and the file."""
    setUp, write, bash, codex = BrokenConfig.setUp, BrokenConfig.write, BrokenConfig.bash, BrokenConfig.codex

    def shaped(self, value):
        with open(self.cfg, 'w') as fh:
            json.dump({'protected_dirs': value, 'gated_models': ['fable']}, fh)

    SHAPES = (('an object', {'lake-data': True}), ('a number', 5), ('null', None), ('a nested list', [['lake-data']]),
              ('a list of objects', [{'path': 'lake-data'}]), ('a non-string member', ['lake-data', 5]),
              ('true', True))

    def test_a_wrong_protected_dirs_shape_denies_every_protected_call(self):
        body = '*** Begin Patch\n*** Add File: lake-data/n.txt\n+hi\n*** End Patch\n'
        for label, value in self.SHAPES:
            with self.subTest(label):
                self.setUp()
                self.shaped(value)
                for out in (self.write('lake-data/x.txt'), self.write('plain/x.txt'), self.bash('rm lake-data/x.txt'),
                            self.bash('ls'),
                            self.codex('pre-patch', {'tool_name': 'apply_patch', 'tool_input': {'command': body},
                                                     'cwd': self.tmp}),
                            run_hook('guard.py', {'tool_name': 'Agent', 'cwd': self.tmp, 'tool_input': {
                                'subagent_type': 'worker', 'model': 'fable'}}, local=self.local)):
                    self.assertEqual(decision(out), 'deny', label)
                    self.assertIn(self.cfg, reason(out))
                    self.assertIn('protected_dirs', reason(out))
                    self.assertIn('a string', reason(out))  # the repair: the shape the setting needs
                    self.assertNotIn('\n', reason(out))

    def test_the_repair_and_the_advisory_hooks_still_run(self):
        self.shaped(5)
        self.assertIsNone(decision(self.write(self.cfg)))
        out = subprocess.run([sys.executable, os.path.join(HOOKS, 'session_start.py')], input=json.dumps(
            {'cwd': self.tmp, 'session_id': 's'}), capture_output=True, text=True, env=env_for(self.local), timeout=30)
        self.assertEqual(out.returncode, 0)
        self.assertNotIn('"deny"', out.stdout)

    def test_every_setting_the_kit_reads_has_a_checked_shape(self):
        for key, value in WRONG.items():
            with self.subTest(key):
                top = key.partition('.')[0]
                with open(self.cfg, 'w') as fh:
                    json.dump({top: value}, fh)
                got = config_error_for(self.local)
                self.assertIn(self.cfg, got)
                self.assertIn(' sets ' + key, got)

    def test_valid_files_and_blank_members_are_not_errors(self):
        example = os.path.join(os.path.dirname(HOOKS), '..', 'config.example.json')
        shutil.copyfile(example, self.cfg)
        self.assertEqual(config_error_for(self.local), '')
        with open(self.cfg, 'w') as fh:
            json.dump({'protected_dirs': ['lake-data', '', '  '], 'gated_models': 'fable', 'pr_gate': {
                'repos': '*', 'test_commands': {'acme/shop': ['make', 'test']}}, 'protected_supabase': ['ref'],
                'codex': {'models': {}}, 'routing': {'claude_week_limit_pct': 70.5}, 'some_future_key': {'x': 1}}, fh)
        self.assertEqual(config_error_for(self.local), '')
        self.assertEqual(decision(self.write('lake-data/x.txt')), 'deny')
        self.assertIsNone(decision(self.bash('cat lake-data/x.txt')))

    def test_the_type_table_covers_every_key_the_code_reads(self):
        """A census of the sources: every config key read in bin/ and claude/hooks/ has a row in CONFIG_TYPES."""
        import re
        script = ('import json, sys; sys.path.insert(0, sys.argv[1]); import common; print(json.dumps({k: sorted(v) '
                  'if isinstance(v, dict) else None for k, v in common.CONFIG_TYPES.items()}))')
        out = subprocess.run([sys.executable, '-c', script, HOOKS], capture_output=True, text=True, timeout=30,
                             env=env_for(self.local))
        types = json.loads(out.stdout or '{}')  # read in a fresh process: this suite never imports the hooks itself
        core = os.path.dirname(os.path.dirname(HOOKS))
        read = set()
        for folder in ('bin', os.path.join('claude', 'hooks')):
            for name in os.listdir(os.path.join(core, folder)):
                if not name.endswith('.py'):
                    continue
                with open(os.path.join(core, folder, name), encoding='utf-8') as fh:
                    text = fh.read()
                read.update(re.findall(r"(?:config\(\)|\bcfg)\.get\('(\w+)'", text))
                read.update('%s.%s' % m for m in re.findall(r"config\(\)\.get\('(\w+)'\) or \{\}\)\.get\('(\w+)'", text))
                read.update('pr_gate.' + m for m in re.findall(r"\bgate\.get\('(\w+)'", text))
        self.assertGreaterEqual(len(read), 25, sorted(read))  # the census found the readers, not nothing
        for key in sorted(read):
            top, _, sub = key.partition('.')
            with self.subTest(key):
                self.assertIn(top, types)
                if sub:
                    self.assertIn(sub, types[top] or [])


if __name__ == '__main__':
    unittest.main()
