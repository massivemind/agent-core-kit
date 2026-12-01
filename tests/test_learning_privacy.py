"""The learning loop stores no secrets and keeps nothing forever: captured and mined text is redacted before it is
written, review bundles redact again, records past learning.retention_days (default 90) are purged, and every file is
0600 in a 0700 folder whatever the umask. Fixture tokens are built at run time; none is a real credential."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import BIN, TEST_CONFIG, make_local, run_hook  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(BIN), 'claude', 'hooks'))
import common  # noqa: E402

TOKEN = 'gh' + 'p_' + 'Q7' * 18  # the shape of a GitHub token, made up
PASSWORD = 'pass' + 'word=' + 'Tr0ub4dor-fixture'
CORRECTION = "No, that's wrong. I told you to never paste %s or %s into a file again." % (TOKEN, PASSWORD)


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


def inbox_text(local):
    inbox = os.path.join(local, 'learning', 'inbox')
    return ''.join(open(os.path.join(inbox, f)).read() for f in sorted(os.listdir(inbox)) if f.endswith('.jsonl'))


def learn(local, *args, home=None):
    env = dict(os.environ, AGENT_CORE_LOCAL=local, HOME=home or tempfile.mkdtemp(prefix='akit-home-'))
    env.pop('AGENT_CORE_DIR', None)
    return subprocess.run([sys.executable, os.path.join(BIN, 'learn.py')] + list(args), capture_output=True, text=True,
                          env=env, timeout=60)


class Privacy(unittest.TestCase):
    def setUp(self):
        self.old_umask = os.umask(0o022)
        self.addCleanup(os.umask, self.old_umask)
        self.local = make_local()

    def capture(self, text):
        run_hook('capture.py', {'hook_event_name': 'UserPromptSubmit', 'prompt': text, 'session_id': 's', 'cwd': '/tmp'},
                 local=self.local)

    def test_a_captured_prompt_is_redacted_before_it_is_stored(self):
        self.capture(CORRECTION)
        text = inbox_text(self.local)
        self.assertIn('told you', text)
        self.assertNotIn(TOKEN, text)
        self.assertNotIn('Tr0ub4dor-fixture', text)
        self.assertIn('[REDACTED]', text)

    def test_learning_files_are_private_whatever_the_umask(self):
        self.capture(CORRECTION)
        inbox = os.path.join(self.local, 'learning', 'inbox')
        self.assertEqual(mode(os.path.join(self.local, 'learning')), 0o700)
        self.assertEqual(mode(inbox), 0o700)
        for f in os.listdir(inbox):
            if f.endswith('.jsonl'):
                self.assertEqual(mode(os.path.join(inbox, f)), 0o600, f)

    def test_mined_context_is_redacted(self):
        home = tempfile.mkdtemp(prefix='akit-home-')
        project = os.path.join(home, '.claude', 'projects', 'p')
        os.makedirs(project)
        with open(os.path.join(project, 's.jsonl'), 'w') as fh:
            fh.write(json.dumps({'type': 'assistant', 'message': {'content': 'I set the key to %s for you.' % TOKEN}}) + '\n')
            fh.write(json.dumps({'type': 'user', 'sessionId': 's', 'cwd': '/tmp', 'timestamp': 't',
                                 'message': {'content': "No, that's wrong. I told you to stop doing that."}}) + '\n')
        out = learn(self.local, 'mine', home=home)
        self.assertEqual(out.returncode, 0, out.stderr)
        text = inbox_text(self.local)
        self.assertIn('stop doing that', text)
        self.assertNotIn(TOKEN, text)

    def test_a_bundle_redacts_records_stored_before_redaction(self):
        inbox = os.path.join(self.local, 'learning', 'inbox')
        os.makedirs(inbox, exist_ok=True)
        with open(os.path.join(inbox, time.strftime('%Y-%m') + '.jsonl'), 'w') as fh:
            fh.write(json.dumps({'id': 'old1', 'kind': 'prompt', 'score': 3, 'text': CORRECTION, 'context': TOKEN,
                                 'ts': time.strftime('%Y-%m-%dT%H:%M:%S')}) + '\n')
        out = learn(self.local, 'bundle')
        self.assertEqual(out.returncode, 0, out.stderr)
        bundle = out.stdout.split('bundle: ', 1)[1].split('\n', 1)[0].strip()
        text = open(bundle).read()
        self.assertIn('Captured:', text)
        self.assertNotIn(TOKEN, text)
        self.assertEqual(mode(bundle), 0o600)
        self.assertEqual(mode(os.path.dirname(bundle)), 0o700)

    def test_records_past_the_retention_are_purged(self):
        local = make_local(dict(TEST_CONFIG, learning={'retention_days': 30}))
        inbox = os.path.join(local, 'learning', 'inbox')
        os.makedirs(inbox, exist_ok=True)
        old = time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(time.time() - 200 * 86400))
        new = time.strftime('%Y-%m-%dT%H:%M:%S')
        with open(os.path.join(inbox, old[:7] + '.jsonl'), 'w') as fh:
            fh.write(json.dumps({'id': 'gone', 'kind': 'prompt', 'text': 'old lesson', 'ts': old}) + '\n')
        with open(os.path.join(inbox, new[:7] + '.jsonl'), 'a') as fh:
            fh.write(json.dumps({'id': 'kept', 'kind': 'prompt', 'text': 'new lesson', 'ts': new}) + '\n')
        out = learn(local, 'purge')
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        text = inbox_text(local)
        self.assertIn('new lesson', text)
        self.assertNotIn('old lesson', text)

    def test_retention_has_a_default_and_is_documented(self):
        self.assertEqual(common.DEFAULTS.get('learning', {}).get('retention_days'), 90)
        with open(os.path.join(os.path.dirname(BIN), 'README.md')) as fh:
            self.assertTrue('learning.retention_days' in fh.read(), 'README documents learning.retention_days')


if __name__ == '__main__':
    unittest.main()
