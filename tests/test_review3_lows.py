"""The LOW findings of review AGENT-CORE-KIT-FIX-REVIEW-3: a key given twice in local/config.json is a config error
(the guards deny, naming it, as for a setting of the wrong type); applying a Codex patch's hunks reads the clock, so a
huge update of a big file is denied before Codex kills the hook; escapes in a double-quoted YAML value or key are
decoded, so a definition that spells a gated model that way asks; and the four mutants that survived it are killed (a
true or false given for a number, an unclosed frontmatter block, a repeated model key with the gated value first; the
-p readings are tests/test_diff_headers.py)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import CORE, HOOKS, LOCAL, TEST_CONFIG, env_for, make_local, run_hook  # noqa: E402

os.environ['AGENT_CORE_DIR'] = CORE
os.environ['AGENT_CORE_LOCAL'] = LOCAL
sys.path.insert(0, HOOKS)
import codex_hook  # noqa: E402
import common  # noqa: E402

B, E = '*** Begin Patch\n', '*** End Patch\n'


def decision(out):
    return out['hookSpecificOutput']['permissionDecision'] if out else None


def reason(out):
    return out['hookSpecificOutput']['permissionDecisionReason'] if out else ''


class RepeatedConfigKeys(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='akit-dupkey-')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        os.makedirs(os.path.join(self.tmp, 'lake-data'))
        self.local = make_local({'protected_dirs': ['lake-data']})
        self.addCleanup(shutil.rmtree, self.local, True)
        self.cfg = os.path.join(self.local, 'config.json')

    def config(self, text):
        with open(self.cfg, 'w') as fh:
            fh.write(text)

    def bash(self, command):
        return run_hook('guard.py', {'tool_name': 'Bash', 'tool_input': {'command': command}, 'cwd': self.tmp},
                        local=self.local)

    def test_a_key_given_twice_is_a_config_error(self):
        for text, key in (('{"protected_dirs": ["lake-data"], "protected_dirs": []}', 'protected_dirs'),
                          ('{"protected_dirs": ["lake-data"], "pr_gate": {"enabled": true, "enabled": false}}',
                           'pr_gate.enabled'),
                          ('{"gated_models": ["fable"], "gated_models": ["fable"]}', 'gated_models')):
            with self.subTest(text=text):
                self.config(text)
                for out in (self.bash('touch lake-data/x'), self.bash('ls'),
                            run_hook('budget.py', {'tool_name': 'Write', 'cwd': self.tmp, 'tool_input': {
                                'file_path': os.path.join(self.tmp, 'lake-data', 'x'), 'content': 'x\n'}},
                                local=self.local)):
                    self.assertEqual(decision(out), 'deny')
                    self.assertIn('gives the key %s twice' % key, reason(out))
                self.assertIsNone(decision(run_hook('budget.py', {'tool_name': 'Write', 'cwd': self.tmp, 'tool_input': {
                    'file_path': self.cfg, 'content': '{}\n'}}, local=self.local)))  # the repair goes through

    def test_one_value_per_key_is_fine(self):
        self.config('{"protected_dirs": ["lake-data"], "pr_gate": {"enabled": true}, "_note": "x", "_other": "y"}')
        self.assertIsNone(decision(self.bash('ls')))
        self.assertEqual(decision(self.bash('touch lake-data/x')), 'deny')

    def test_true_or_false_is_not_a_number(self):
        for key in ('spend_limit_usd', 'routing.claude_week_limit_pct', 'learning.retention_days'):
            with self.subTest(key=key):
                head, _, leaf = key.rpartition('.')
                value = {leaf: True}
                self.config(json.dumps({head: value} if head else value))
                out = self.bash('ls')
                self.assertEqual(decision(out), 'deny')
                self.assertIn('sets %s to true' % key, reason(out))


class HunkDeadline(unittest.TestCase):
    def test_applying_hunks_reads_the_clock(self):
        calls = []

        def tick():
            calls.append(1)
            if len(calls) > 50:
                raise codex_hook.PatchTooBig()
        old = '\n'.join('line %d' % i for i in range(2000))
        hunks = [[('-', 'nomatch %d' % i), ('+', 'x')] for i in range(20)]
        with self.assertRaises(codex_hook.PatchTooBig):
            codex_hook.apply_hunks(old, hunks, tick)

    def test_a_huge_update_of_a_big_file_is_answered_before_codex_would_kill_the_hook(self):
        work = tempfile.mkdtemp(prefix='akit-hunks-')
        self.addCleanup(shutil.rmtree, work, True)
        os.makedirs(os.path.join(work, 'e'))
        local = make_local({'protected_dirs': ['d']})
        self.addCleanup(shutil.rmtree, local, True)
        with open(os.path.join(work, 'e', 'big.txt'), 'w') as fh:
            fh.write(''.join('line %d\n' % i for i in range(100000)))
        body = B + '*** Update File: e/big.txt\n' + ''.join('@@\n-nomatch %d\n+x\n' % i for i in range(3000)) + E
        payload = json.dumps({'tool_name': 'apply_patch', 'tool_input': {'command': body}, 'cwd': work})
        limit = common.CODEX_HOOK_TIMEOUTS['pre-patch']
        start = time.monotonic()
        run = subprocess.run([sys.executable, os.path.join(HOOKS, 'codex_hook.py'), 'pre-patch'], input=payload,
                             capture_output=True, text=True, env=env_for(local), timeout=limit)
        self.assertLess(time.monotonic() - start, limit)
        out = json.loads(run.stdout)
        self.assertEqual(decision(out), 'deny')
        self.assertIn('too big to check', reason(out))


class YamlEscapes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='akit-yamlesc-')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, 'home')
        self.project = os.path.join(self.tmp, 'project')
        os.makedirs(os.path.join(self.project, '.git'))
        os.makedirs(self.home)
        self.agents = os.path.join(self.project, '.claude', 'agents')
        os.makedirs(self.agents)

    def agent(self, name, block):
        with open(os.path.join(self.agents, name + '.md'), 'w', encoding='utf-8', newline='') as fh:
            fh.write('---\nname: %s\n%s---\nbody\n' % (name, block) if block is not None else
                     '---\nname: %s\nmodel: sonnet\n' % name)  # every line a key, and no closing ---
        local = make_local(dict(TEST_CONFIG, gated_models=['fable']))
        self.addCleanup(shutil.rmtree, local, True)
        env = {'HOME': self.home, 'CLAUDE_CODE_SUBAGENT_MODEL': '', 'ANTHROPIC_MODEL': 'claude-sonnet-5-5',
               'ANTHROPIC_DEFAULT_OPUS_MODEL': '', 'CLAUDE_CONFIG_DIR': '', 'CLAUDE_CODE_PLUGIN_CACHE_DIR': ''}
        out = run_hook('guard.py', {'tool_name': 'Agent', 'tool_input': {'subagent_type': name}, 'cwd': self.project},
                       env=env, local=local)
        return decision(out), reason(out)

    GATED = {
        'hex escape': 'model: "fa\\x62le"\n',
        'unicode escape': 'model: "\\u0066able"\n',
        'long unicode escape': 'model: "\\U00000066able"\n',
        'escaped key': '"mod\\x65l": fable\n',
        'escaped line break': 'model: "fa\\\n  ble"\n',
        'escaped key and value': '"\\x6dodel": "f\\x61ble"\n',
    }

    def test_an_escaped_gated_model_asks_with_the_gated_message(self):
        for k, (label, block) in enumerate(self.GATED.items()):
            with self.subTest(label):
                d, why = self.agent('esc%d' % k, block)
                self.assertEqual(d, 'ask', label)
                self.assertIn('fable is gated', why, label)

    def test_escaped_ungated_values_pass_and_a_bad_escape_asks(self):
        self.assertEqual(self.agent('plain1', 'model: "son\\x6eet"\n'), (None, ''))
        self.assertEqual(self.agent('plain2', 'description: "a \\"quoted\\" word\\tand a tab"\nmodel: sonnet\n'),
                         (None, ''))
        d, why = self.agent('bad', 'model: "son\\qnet"\n')
        self.assertEqual(d, 'ask')
        self.assertIn('cannot be read', why)

    def test_an_unclosed_block_of_plain_keys_asks(self):
        d, why = self.agent('unclosed', None)
        self.assertEqual(d, 'ask')
        self.assertIn('cannot be read', why)

    def test_every_value_of_a_repeated_model_key_counts_in_either_order(self):
        for name, block in (('gatedfirst', 'model: fable\nmodel: sonnet\n'),
                            ('gatedlast', 'model: sonnet\nmodel: fable\n')):
            with self.subTest(name):
                self.assertEqual(self.agent(name, block)[0], 'ask')


if __name__ == '__main__':
    unittest.main()
