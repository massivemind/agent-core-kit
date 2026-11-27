"""common.redact covers credentials the learning loop can capture (capture.py stores denied shell commands) and a
review can quote: a credential flag followed by a space, a MySQL -p<value>, curl -u user:password, Authorization
headers of any scheme and Basic credentials, bare JWTs, the Stripe, GitLab, npm, Google, Telegram and Slack token
shapes, Slack webhook URLs, and passphrase=, pwd=, auth=.

Every value here is FAKE: built at run time from repeated filler in the documented format, never a real token, and
the assertions report only the shape's name, never the text."""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import CORE, HOOKS, LOCAL  # noqa: E402

os.environ['AGENT_CORE_DIR'] = CORE
os.environ['AGENT_CORE_LOCAL'] = LOCAL
sys.path.insert(0, HOOKS)
import common  # noqa: E402

F = 'Zq9' * 14  # 42 filler characters, letters and digits
DIGITS = '1234567890'
WORD = 'pass' + 'word'


def fake_shapes():
    """{shape name: (text holding a fake value, the fake value that must not survive)}"""
    basic = base64.b64encode(('admin:' + F[:16]).encode()).decode()
    jwt = 'ey' + 'J' + F[:20] + '.' + 'ey' + 'J' + F[:24] + '.' + F[:30]
    hook = 'https://hooks.slack' + '.com/services/T' + DIGITS[:9] + '/B' + DIGITS[:9] + '/' + F[:24]
    return {
        'password flag then a space': ('mysqldump --' + WORD + ' ' + F + ' -h db.invalid', F),
        'api key flag then a space': ('tool --api-key ' + F + ' run', F),
        'token flag then a space': ('gh-like --token "' + F + '" list', F),
        'mysql -p attached': ('mysql -u root -p' + F + ' shop', F),
        'mariadb -p attached': ('mariadb -h db.invalid -p' + F, F),
        'sshpass -p': ('sshpass -p ' + F + ' ssh host.invalid', F),
        'curl -u user:password': ('curl -u admin:' + F + ' https://x.invalid', F),
        'curl --user=user:password': ('curl -s --user=admin:' + F + ' https://x.invalid', F),
        'curl -uuser:password attached': ('curl -uadmin:' + F + ' https://x.invalid', F),
        'authorization basic header': ('Authorization: Basic ' + F, F),
        'authorization token header': ('-H "Authorization: Token ' + F + '"', F),
        'basic credentials anywhere': ('sent Basic ' + basic + ' to the proxy', basic),
        'bare jwt': ('cookie was ' + jwt + ' today', F[:24]),
        'stripe secret key': ('sk' + '_live_' + F, F),
        'stripe restricted key': ('rk' + '_test_' + F, F),
        'stripe webhook secret': ('wh' + 'sec_' + F, F),
        'gitlab personal token': ('gl' + 'pat-' + F[:20], F[:20]),
        'gitlab deploy token': ('gl' + 'dt-' + F[:24], F[:24]),
        'npm token': ('np' + 'm_' + F[:36], F[:36]),
        'google api key': ('AI' + 'za' + F[:35], F[:35]),
        'google oauth access token': ('ya' + '29.' + F, F),
        'google client secret': ('GOC' + 'SPX-' + F[:28], F[:28]),
        'telegram bot token': ('token ' + DIGITS[:9] + ':' + 'AA' + F[:33], F[:33]),
        'telegram bot api url': ('https://api.telegram' + '.org/bot' + DIGITS[:9] + ':' + 'AA' + F[:33] + '/getMe',
                                 F[:33]),
        'slack app token': ('xa' + 'pp-1-' + F[:30], F[:30]),
        'slack webhook url': ('posted to ' + hook, F[:24]),
        'passphrase=': ('pass' + 'phrase=' + F, F),
        'pwd=': ('pw' + 'd=' + F, F),
        'auth=': ('auth=' + F, F),
        'credentials:': ('credentials: ' + F, F),
    }


NOT_SECRETS = ['mkdir -p build', 'docker run -p 8080:80 img', 'ssh -p 22 host.invalid', 'sort --key 2 file',
               'PWD=/home/someone make', 'auth: true', 'the token is missing', 'authorization: required',
               'a basic understanding', 'mysql -u root -p shop', 'git log -p HEAD', '--pass-through x',
               'curl https://x.invalid/a:b']


class Shapes(unittest.TestCase):
    def test_every_documented_shape_is_redacted(self):
        missed = []
        for name, (text, value) in fake_shapes().items():
            out, count = common.redact(text)
            if value in out or not count:
                missed.append(name)
        self.assertEqual(missed, [], 'shapes left in the text')

    def test_ordinary_text_is_left_alone(self):
        changed = [t for t in NOT_SECRETS if common.redact(t)[0] != t]
        self.assertEqual(changed, [])

    def test_redaction_is_stable(self):
        for name, (text, value) in fake_shapes().items():
            once = common.redact(text)[0]
            self.assertTrue(common.redact(once)[0] == once, name)  # the message names the shape only


class Stored(unittest.TestCase):
    def test_a_captured_denied_command_is_stored_without_its_credential(self):
        local = tempfile.mkdtemp(prefix='akit-redact-')
        self.addCleanup(shutil.rmtree, local, True)
        text, value = fake_shapes()['curl -u user:password']
        code = ('import sys; sys.path.insert(0, %r); import common; '
                'common.append_inbox({"kind": "denied", "tool": "claude", "text": sys.argv[1]})' % HOOKS)
        out = subprocess.run([sys.executable, '-c', code, text], capture_output=True, text=True, timeout=30,
                             env=dict(os.environ, AGENT_CORE_DIR=CORE, AGENT_CORE_LOCAL=local))
        self.assertEqual(out.returncode, 0, 'append_inbox failed')
        inbox = os.path.join(local, 'learning', 'inbox')
        stored = ''.join(open(os.path.join(inbox, f), encoding='utf-8').read() for f in os.listdir(inbox))
        self.assertTrue(stored.strip(), 'nothing was stored')
        self.assertFalse(value in stored, 'the fake credential reached the inbox')
        self.assertIn(common.REDACTED, json.loads(stored.splitlines()[0])['text'])


if __name__ == '__main__':
    unittest.main()
