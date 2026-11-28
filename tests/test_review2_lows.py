"""The LOW findings of review AGENT-CORE-KIT-FIX-REVIEW-2: a hard link to a protected file is neither made nor
written through; the agent resolver reads the frontmatter the way YAML does (quoted keys, folded and literal scalars,
continuation lines, anchors, a model line past 16 KiB, blank lines before the block) and asks when it cannot read it,
and an Agent call with no subagent_type is judged by the user's general-purpose definition; the redaction shapes the
review listed are redacted and prose after a bare auth: or key: is left alone; a huge Codex patch is denied before
Codex's own hook timeout; a SQL statement split inside a keyword over two fields is denied.

Every credential-shaped value here is FAKE, built at run time from filler; assertions name only the shape."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import CORE, HOOKS, LOCAL, TEST_CONFIG, bash, env_for, make_local, run_hook  # noqa: E402

os.environ['AGENT_CORE_DIR'] = CORE  # the in-process import sees the same kit and local/ as the other suites
os.environ['AGENT_CORE_LOCAL'] = LOCAL
sys.path.insert(0, HOOKS)
import common  # noqa: E402

B, E = '*** Begin Patch\n', '*** End Patch\n'


def decision(out):
    return out['hookSpecificOutput']['permissionDecision'] if out else None


def reason(out):
    return out['hookSpecificOutput']['permissionDecisionReason'] if out else ''


def codex_patch(body, cwd, local, timeout=30):
    out = subprocess.run([sys.executable, os.path.join(HOOKS, 'codex_hook.py'), 'pre-patch'],
                         input=json.dumps({'tool_name': 'apply_patch', 'tool_input': {'command': body}, 'cwd': cwd}),
                         capture_output=True, text=True, env=env_for(local), timeout=timeout)
    return json.loads(out.stdout) if out.stdout.strip() else None


class HardLinks(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix='akit-links-')
        self.addCleanup(shutil.rmtree, self.work, True)
        for folder in ('lake-data', 'plain'):
            os.makedirs(os.path.join(self.work, folder))
        self.kept = os.path.join(self.work, 'lake-data', 'p.txt')
        with open(self.kept, 'w') as fh:
            fh.write('one\n')
        os.link(self.kept, os.path.join(self.work, 'plain', 'hl.txt'))  # a second name for the protected file
        with open(os.path.join(self.work, 'plain', 'single.txt'), 'w') as fh:
            fh.write('one\n')
        self.local = make_local({'protected_dirs': ['lake-data']})
        self.open = make_local({'protected_dirs': []})
        for local in (self.local, self.open):
            self.addCleanup(shutil.rmtree, local, True)

    def shell(self, command, local=None):
        d, out = bash(command, cwd=self.work, local=local or self.local)
        return d, reason(out) if out else ''

    def test_a_hard_link_to_a_protected_file_is_not_made(self):
        for command in ('ln lake-data/p.txt plain/h2.txt', 'ln -f lake-data/p.txt plain/', 'link lake-data/p.txt plain/h3',
                        'cp -l lake-data/p.txt plain/h4.txt', 'cp --link lake-data/p.txt plain/h5.txt',
                        'cp -al lake-data plain/copy', 'ln -t plain lake-data/p.txt'):
            with self.subTest(command=command):
                d, why = self.shell(command)
                self.assertEqual(d, 'deny')
                self.assertIn('hard link', why)
        for command in ('ln -s lake-data/p.txt plain/s.txt', 'cp lake-data/p.txt plain/copy.txt',
                        'ln plain/single.txt plain/h6.txt'):
            with self.subTest(command=command):
                self.assertEqual(self.shell(command), (None, ''))

    def test_a_write_through_a_hard_linked_file_is_denied(self):
        write = run_hook('budget.py', {'tool_name': 'Write', 'cwd': self.work,
                                       'tool_input': {'file_path': 'plain/hl.txt', 'content': 'x\n'}}, local=self.local)
        self.assertEqual(decision(write), 'deny')
        self.assertIn('2 hard links', reason(write))
        for body in (B + '*** Update File: plain/hl.txt\n@@\n-one\n+uno\n' + E,
                     B + '*** Add File: plain/hl.txt\n+uno\n' + E,
                     B + '*** Update File: plain/single.txt\n*** Move to: plain/hl.txt\n@@\n-one\n+uno\n' + E):
            with self.subTest(body=body):
                out = codex_patch(body, self.work, self.local)
                self.assertEqual(decision(out), 'deny')
                self.assertIn('hard links', reason(out))
        for command in ('echo x > plain/hl.txt', 'echo x >> plain/hl.txt', 'printf x | tee plain/hl.txt',
                        'truncate -s 0 plain/hl.txt', 'cp plain/single.txt plain/hl.txt', 'chmod 600 plain/hl.txt',
                        'dd if=/dev/zero of=plain/hl.txt count=1'):
            with self.subTest(command=command):
                d, why = self.shell(command)
                self.assertEqual(d, 'deny')
                self.assertIn('hard links', why)

    def test_single_files_and_unprotected_setups_pass(self):
        self.assertIsNone(decision(run_hook('budget.py', {'tool_name': 'Write', 'cwd': self.work, 'tool_input': {
            'file_path': 'plain/single.txt', 'content': 'x\n'}}, local=self.local)))
        self.assertIsNone(decision(codex_patch(B + '*** Delete File: plain/hl.txt\n' + E, self.work, self.local)))
        for command in ('echo x > plain/single.txt', 'mv plain/single.txt plain/hl.txt', 'cat plain/hl.txt'):
            with self.subTest(command=command):
                self.assertEqual(self.shell(command), (None, ''))
        self.assertIsNone(decision(run_hook('budget.py', {'tool_name': 'Write', 'cwd': self.work, 'tool_input': {
            'file_path': 'plain/hl.txt', 'content': 'x\n'}}, local=self.open)))
        self.assertEqual(self.shell('echo x > plain/hl.txt', self.open), (None, ''))
        self.assertEqual(self.shell('ln lake-data/p.txt plain/h7', self.open), (None, ''))


class Frontmatter(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='akit-yaml-')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, 'home')
        self.project = os.path.join(self.tmp, 'project')
        os.makedirs(os.path.join(self.project, '.git'))
        self.agents = os.path.join(self.project, '.claude', 'agents')
        os.makedirs(self.agents)
        os.makedirs(os.path.join(self.home, '.claude', 'agents'))

    def write(self, name, text, user=False):
        folder = os.path.join(self.home, '.claude', 'agents') if user else self.agents
        with open(os.path.join(folder, name + '.md'), 'w', encoding='utf-8', newline='') as fh:
            fh.write(text)

    def agent(self, tool_input):
        local = make_local(dict(TEST_CONFIG, gated_models=['fable']))
        self.addCleanup(shutil.rmtree, local, True)
        env = {'HOME': self.home, 'CLAUDE_CODE_SUBAGENT_MODEL': '', 'ANTHROPIC_MODEL': 'claude-sonnet-5-5',
               'ANTHROPIC_DEFAULT_OPUS_MODEL': '', 'CLAUDE_CONFIG_DIR': '', 'CLAUDE_CODE_PLUGIN_CACHE_DIR': ''}
        out = run_hook('guard.py', {'tool_name': 'Agent', 'tool_input': tool_input, 'cwd': self.project}, env=env,
                       local=local)
        return decision(out), reason(out)

    FORMS = {
        'quoted key': '---\nname: {n}\n"model": {m}\n---\nbody\n',
        'single-quoted key': "---\nname: {n}\n'model': {m}\n---\nbody\n",
        'folded scalar': '---\nname: {n}\nmodel: >-\n  {m}\n---\nbody\n',
        'literal scalar': '---\nname: {n}\nmodel: |\n  {m}\n---\nbody\n',
        'plain value on the next line': '---\nname: {n}\nmodel:\n  {m}\n---\nbody\n',
        'quoted value': '---\nname: {n}\nmodel: "{m}"\n---\nbody\n',
        'tagged value': '---\nname: {n}\nmodel: !!str {m}\n---\nbody\n',
        'anchor and alias': '---\nname: {n}\nx-default: &chosen {m}\nmodel: *chosen\n---\nbody\n',
        'a model line past 16 KiB': '---\nname: {n}\ndescription: ' + 'x' * 17000 + '\nmodel: {m}\n---\nbody\n',
        'blank lines before the block': '\n\n---\nname: {n}\nmodel: {m}\n---\nbody\n',
        'crlf line ends': '---\r\nname: {n}\r\nmodel: {m}\r\n---\r\nbody\r\n',
        'a comment after the value': '---\nname: {n}\nmodel: {m}  # chosen for depth\n---\nbody\n',
    }

    def test_each_yaml_form_of_a_gated_model_asks_with_the_gated_message(self):
        for k, (label, form) in enumerate(self.FORMS.items()):
            with self.subTest(label):
                self.write('f%d' % k, form.format(n='form%d' % k, m='fable'))
                d, why = self.agent({'subagent_type': 'form%d' % k})
                self.assertEqual(d, 'ask', label)
                self.assertIn('fable is gated', why, label)

    def test_the_same_forms_of_an_ungated_model_pass(self):
        for k, (label, form) in enumerate(self.FORMS.items()):
            with self.subTest(label):
                self.write('s%d' % k, form.format(n='sonnet%d' % k, m='sonnet'))
                self.assertEqual(self.agent({'subagent_type': 'sonnet%d' % k}), (None, ''), label)

    def test_a_block_it_cannot_read_asks(self):
        for k, (label, text) in enumerate((
                ('no closing ---', '---\nname: open{k}\nmodel: sonnet\nbody without an end\n'),
                ('a line that is not a key', '---\nname: open{k}\nmodel: sonnet\n- stray item\n---\nbody\n'),
                ('a key glued to its value', '---\nname: open{k}\nmodel:sonnet\n---\nbody\n'),
                ('an alias of no anchor', '---\nname: open{k}\nmodel: *nowhere\n---\nbody\n'))):
            with self.subTest(label):
                self.write('open%d' % k, text.format(k=k))
                d, why = self.agent({'subagent_type': 'open%d' % k})
                self.assertEqual(d, 'ask', label)
                self.assertIn('cannot be read', why, label)
        with open(os.path.join(self.agents, 'wide.md'), 'w', encoding='utf-16') as fh:
            fh.write('---\nname: wide\nmodel: sonnet\n---\nbody\n')
        self.assertEqual(self.agent({'subagent_type': 'wide'})[0], 'ask')

    def test_a_repeated_model_key_counts_every_value(self):
        self.write('twice', '---\nname: twice\nmodel: sonnet\nmodel: fable\n---\nbody\n')
        self.assertEqual(self.agent({'subagent_type': 'twice'})[0], 'ask')

    def test_no_subagent_type_is_the_users_general_purpose_definition(self):
        self.assertEqual(self.agent({'prompt': 'x'}), (None, ''))  # the built-in: the main model, here not gated
        self.write('general-purpose', '---\nname: general-purpose\nmodel: fable\n---\nbody\n', user=True)
        d, why = self.agent({'prompt': 'x'})
        self.assertEqual(d, 'ask')
        self.assertIn('fable is gated', why)
        self.assertEqual(self.agent({'prompt': 'x', 'model': 'sonnet'}), (None, ''))  # the call's own model wins


F = 'Qz7' * 12
H = 'a1b2c3d4' * 5
WORD = 'pass' + 'word'


class RedactionShapes(unittest.TestCase):
    SHAPES = {
        'redis url, empty user': ('redis://:' + F + '@cache.invalid:6379/0', F),
        'a token as the url user': ('https://' + H + '@git.invalid/org/repo.git', H),
        'docker login -p': ('docker login -u bob -p ' + F + ' registry.invalid', F),
        'podman login -p attached': ('podman login -u bob -p' + F + ' registry.invalid', F),
        'npmrc _authToken=': ('npm config set //registry.invalid/:_auth' + 'Token=' + H, H),
        'npmrc _auth=': ('_auth=' + H, H),
        '--secret-key value': ('tool --secret' + '-key ' + F + ' sync', F),
        '--access-key value': ('tool --access' + '-key ' + F + ' sync', F),
        'cookie header': ('curl -H "Cookie: sessionid=' + F + '" https://x.invalid', F),
        'zip -P': ('zip -P ' + F + ' out.zip f', F),
        'unzip -P': ('unzip -P ' + F + ' in.zip', F),
        '7z -p attached': ('7z x -p' + F + ' in.7z', F),
        'auth: a credential': ('auth: ' + F, F),
        'key: a credential': ('key: ' + H, H),
    }
    PROSE = ['git commit -m "fix auth: token refresh loop"', 'the primary key: id', 'auth: required', 'key: value',
             'cookie: chocolate chip', 'zip -r out.zip src', 'docker login registry.invalid', 'git log -p HEAD',
             'https://alex@bitbucket.invalid/team/repo.git', 'ssh://git@host.invalid/x']

    def test_every_listed_shape_is_redacted(self):
        missed = [name for name, (text, value) in self.SHAPES.items() if value in common.redact(text)[0]]
        self.assertEqual(missed, [], 'shapes left in the text')

    def test_prose_and_ordinary_commands_are_left_alone(self):
        self.assertEqual([t for t in self.PROSE if common.redact(t)[0] != t], [])


class PatchDeadline(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix='akit-deadline-')
        self.addCleanup(shutil.rmtree, self.work, True)
        os.makedirs(os.path.join(self.work, 'lake-data'))
        self.local = make_local({'protected_dirs': ['lake-data']})
        self.addCleanup(shutil.rmtree, self.local, True)

    @staticmethod
    def huge(count):
        return B + ''.join('*** Add File: e/f%06d.txt\n+x\n' % i for i in range(count)) + \
            '*** Add File: lake-data/a.txt\n+hi\n' + E

    def test_parsing_and_header_checks_stop_at_the_deadline(self):
        """With half a second of the budget left, a patch of 300,000 headers is denied as too big within about that
        half second: the parse and the header-like scan read the clock, not only the per-file loop."""
        script = ('import json, sys, time; sys.path.insert(0, sys.argv[1]); import codex_hook; '
                  'codex_hook.STARTED = time.monotonic() - (codex_hook.time_left("pre-patch") - 0.5); '
                  'data = json.load(sys.stdin); t = time.monotonic(); out = codex_hook.pre_patch(data); '
                  'print(json.dumps({"out": out, "took": time.monotonic() - t}))')
        payload = json.dumps({'tool_name': 'apply_patch', 'tool_input': {'command': self.huge(300000)}, 'cwd': self.work})
        run = subprocess.run([sys.executable, '-c', script, HOOKS], input=payload, capture_output=True, text=True,
                             env=env_for(self.local), timeout=60)
        got = json.loads(run.stdout)
        self.assertIn('too big to check', got['out'])
        self.assertLess(got['took'], 3.0)

    def test_a_huge_patch_is_answered_before_codex_would_kill_the_hook(self):
        start = time.monotonic()
        out = codex_patch(self.huge(300000), self.work, self.local, timeout=common.CODEX_HOOK_TIMEOUTS['pre-patch'])
        self.assertEqual(decision(out), 'deny')
        self.assertLess(time.monotonic() - start, common.CODEX_HOOK_TIMEOUTS['pre-patch'])


class SqlSplitInsideAKeyword(unittest.TestCase):
    def test_a_statement_split_inside_a_keyword_is_denied(self):
        cut = 'DR', 'OP TA' + 'BLE users'
        for tool_input in ({'a': cut[0], 'b': cut[1]}, {'parts': list(cut)}, {'q': {'head': cut[0], 'tail': cut[1]}}):
            with self.subTest(tool_input=tool_input):
                out = run_hook('guard.py', {'tool_name': 'mcp__db__execute_sql', 'tool_input': tool_input,
                                            'cwd': CORE})
                self.assertEqual(decision(out), 'deny')
        self.assertIsNone(decision(run_hook('guard.py', {'tool_name': 'mcp__db__execute_sql', 'tool_input': {
            'a': 'select name from drivers', 'b': 'where id = 1'}, 'cwd': CORE})))


if __name__ == '__main__':
    unittest.main()
