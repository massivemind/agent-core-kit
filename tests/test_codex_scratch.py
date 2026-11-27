"""codex_scratch.py: a scratch Codex home gets no credential file from the real one, and a scratch run inherits only an
explicit allowlist of environment variables (no tokens, keys or agent sockets), which the script's header lists."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import BIN, env_for, make_local  # noqa: E402

sys.path.insert(0, BIN)
import codex_scratch  # noqa: E402


class Scratch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='akit-scratch-')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.real = os.path.join(self.tmp, 'real-codex')
        os.makedirs(self.real)
        with open(os.path.join(self.real, 'auth.json'), 'w') as fh:
            json.dump({'fixture': 'not a credential'}, fh)
        with open(os.path.join(self.real, 'config.toml'), 'w') as fh:
            fh.write('model = "m"\n')

    def test_make_copies_no_credential_file(self):
        d = os.path.join(self.tmp, 'scratch')
        run_env = env_for(make_local({}), CODEX_HOME=self.real, HOME=os.path.join(self.tmp, 'home'),
                          GIT_CONFIG_NOSYSTEM='1')
        out = subprocess.run([sys.executable, os.path.join(BIN, 'codex_scratch.py'), 'make', d], capture_output=True,
                             text=True, env=run_env, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(sorted(os.listdir(os.path.join(d, 'codex-home'))), ['config.toml'])
        self.assertIn('codex login', out.stderr)

    def test_a_run_inherits_only_the_allowlist(self):
        planted = {'GH_TOKEN': 'fixture', 'GITHUB_TOKEN': 'fixture', 'OPENAI_API_KEY': 'fixture',
                   'ANTHROPIC_API_KEY': 'fixture', 'SSH_AUTH_SOCK': '/nonexistent/agent.sock',
                   'GPG_AGENT_INFO': '/nonexistent/gpg', 'AWS_SECRET_ACCESS_KEY': 'fixture', 'MY_SERVICE_PASSWORD': 'x',
                   'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'}
        with mock.patch.dict(os.environ, planted):
            got = codex_scratch.env_for(self.tmp)
        for name in ('GH_TOKEN', 'GITHUB_TOKEN', 'OPENAI_API_KEY', 'ANTHROPIC_API_KEY', 'SSH_AUTH_SOCK',
                     'GPG_AGENT_INFO', 'AWS_SECRET_ACCESS_KEY', 'MY_SERVICE_PASSWORD'):
            self.assertNotIn(name, got)
        self.assertEqual((got['PATH'], got['LANG']), ('/usr/bin:/bin', 'C.UTF-8'))
        self.assertEqual(got['CODEX_HOME'], os.path.join(self.tmp, 'codex-home'))
        self.assertEqual(got['HOME'], os.path.join(self.tmp, 'home'))
        scratch_paths = {'CODEX_HOME', 'HOME', 'AGENT_CORE_DIR', 'SCRATCH_SENTINELS'}
        self.assertLessEqual(set(got) - scratch_paths, set(getattr(codex_scratch, 'ENV_ALLOW', ())))

    def test_the_header_documents_what_a_run_gets(self):
        allow = getattr(codex_scratch, 'ENV_ALLOW', None)
        self.assertTrue(allow)
        for name in allow:
            self.assertIn(name, codex_scratch.__doc__)
        self.assertIn('No credential file', codex_scratch.__doc__)


if __name__ == '__main__':
    unittest.main()
