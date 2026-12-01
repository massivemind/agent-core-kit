"""The kit has its own CI gate (the whole suite on push and pull request, read-only token, actions pinned to full
commit SHAs, every job time-boxed), and the README states the Claude Code and Codex CLI versions the hooks support."""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import CORE, HOOKS  # noqa: E402

WORKFLOW = os.path.join(CORE, '.github', 'workflows', 'ci.yml')


def read(path):
    with open(path, encoding='utf-8') as fh:
        return fh.read()


class Workflow(unittest.TestCase):
    def setUp(self):
        self.assertTrue(os.path.isfile(WORKFLOW), 'the kit has no root CI workflow')
        self.text = read(WORKFLOW)

    def test_it_runs_the_suite_on_push_and_pull_request(self):
        on = self.text.split('\non:', 1)[1].split('\n\n', 1)[0]
        self.assertIn('push:', on)
        self.assertIn('pull_request:', on)
        self.assertRegex(self.text, r'run: python3? -m unittest discover -s tests')

    def test_actions_are_pinned_to_full_commit_shas(self):
        uses = re.findall(r'uses:\s*(\S+)', self.text)
        self.assertTrue(uses)
        for ref in uses:
            self.assertRegex(ref, r'^[\w.-]+/[\w.-]+@[0-9a-f]{40}$', ref)

    def test_the_token_is_read_only_and_every_job_has_a_timeout(self):
        perms = self.text.split('\npermissions:', 1)[1].split('\n\n', 1)[0]
        self.assertEqual(perms.split(), ['contents:', 'read'])
        self.assertNotRegex(self.text, r':\s*write\b')
        jobs = self.text.split('\njobs:\n', 1)[1]
        names = re.findall(r'^  ([\w-]+):\s*$', jobs, re.M)
        self.assertTrue(names)
        blocks = re.split(r'^  [\w-]+:\s*$', jobs, flags=re.M)[1:]
        for name, block in zip(names, blocks):
            self.assertRegex(block, r'(?m)^    timeout-minutes: \d+$', name)


class Versions(unittest.TestCase):
    def test_the_readme_states_the_supported_cli_versions(self):
        requirements = read(os.path.join(CORE, 'README.md')).split('## Requirements', 1)[1].split('\n## ', 1)[0]
        claude = re.search(r'Claude Code CLI[^\n]*?v?(\d+\.\d+\.\d+) or later', requirements)
        codex = re.search(r'Codex CLI[^\n]*?(\d+\.\d+)(?:\.\d+)? or later', requirements)
        self.assertTrue(claude, 'README Requirements names no minimum Claude Code version')
        self.assertTrue(codex, 'README Requirements names no minimum Codex CLI version')
        checked = re.search(r'checked on codex-cli (\d+\.\d+)', read(os.path.join(HOOKS, 'codex_hook.py')))
        self.assertEqual(checked.group(1), codex.group(1), 'the adapter and the README name the same Codex version')


if __name__ == '__main__':
    unittest.main()
