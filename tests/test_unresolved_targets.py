"""A write target the guard cannot place stays denied while protected folders are configured, but (review
AGENT-CORE-KIT-FIX-REVIEW-3, third MEDIUM; the hub's ruling) the guard first resolves the common forms: $PWD, $HOME and
$TMPDIR from the hook's own environment (and $(pwd)), cd "$(mktemp -d)" and cd "$(git rev-parse --show-toplevel)"
(where cd "" would leave it if the command failed), and a variable set from $(mktemp ...) or $(git rev-parse
--show-toplevel) right before &&. Every remaining refusal of a target it cannot place names that target and says how
to write it as a literal path; "This writes to a protected folder" is kept for a target that really is in one.
Nothing here writes anything: every command only goes through guard.py."""
import io
import os
import shutil
import sys
import tarfile
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import bash, make_local  # noqa: E402

URL = 'https://example.invalid/x.tgz'
LAKE = 'This writes to a protected folder'

RESOLVED = [  # the hook resolves the target, and it is outside every protected folder
    'mkdir -p "$TMPDIR/x"', 'touch "$TMPDIR/x"', 'echo hi > "$TMPDIR/x"', 'curl -sS -o "$TMPDIR/x.tgz" ' + URL,
    'tar -xf plain/a.tar -C "$TMPDIR"', 'mkdir -p "$PWD/build"', 'mkdir -p "$(pwd)/build"', 'cd plain && touch "$PWD/n"',
    'mkdir -p "$HOME/.cache/tool"', 'd=$(mktemp -d) && mkdir -p "$d/x"', 'd=$(mktemp -d) && tar -xf plain/a.tar -C "$d"',
    'd=$(mktemp -d) && curl -o "$d/x" ' + URL + ' && wget -P "$d" ' + URL, 'f=$(mktemp) && curl -o "$f" ' + URL,
    'd="$(mktemp -d -t akit.XXXXXX)" && touch "$d/x"', 'cd "$(mktemp -d)" && touch x && wget -q ' + URL,
    'cd "$(mktemp -d)" && curl -LO ' + URL, 'cd "$(git rev-parse --show-toplevel)" && mkdir -p build',
    'top=$(git rev-parse --show-toplevel) && mkdir -p "$top/build"',
]

PROTECTED = [  # resolved, and in a protected folder: the protected-folder message
    'mkdir -p "$PWD/lake-data/x"', 'cd lake-data && mkdir -p "$PWD/x"', 'mkdir -p "$(pwd)/lake-data"',
    'cd lake-data && d=$(mktemp -d keep.XXXXXX) && touch "$d/x"', 'cd plain && cd "$(git rev-parse --show-toplevel)" && touch lake-data/x',
    'cd lake-data && cd "$(mktemp -d)" && touch x', 'cd lake-data && cd "$(git rev-parse --show-toplevel)" && touch x',
]

UNPLACED = {  # the target, as the message names it
    'mkdir -p "$OUT_DIR"': '$OUT_DIR', 'mkdir -p build/$(date +%F)': 'build/$(date +%F)', 'curl -o "$OUT" ' + URL: '$OUT',
    'echo hi > "$LOG"': '$LOG', 'tar -xf plain/a.tar -C "$DEST"': '$DEST', 'd=$(mktemp -d); touch "$d/f"': '$d/f',
    'cd "$REPO" && mkdir -p build': 'build', 'gzip "$LOGFILE"': '$LOGFILE', 'dd if=/dev/zero of="$IMG" count=1': '$IMG',
    'for d in a b; do mkdir -p "out/$d"; done': 'out/$d', 'mkdir -p "${BUILD_DIR:-build}"': '${BUILD_DIR:-build}',
}


class UnresolvedTargets(unittest.TestCase):
    def setUp(self):
        self.work = os.path.realpath(tempfile.mkdtemp(prefix='akit-unplaced-'))
        self.addCleanup(shutil.rmtree, self.work, True)
        for folder in ('lake-data', 'plain', '.git'):
            os.makedirs(os.path.join(self.work, folder))
        with tarfile.open(os.path.join(self.work, 'plain', 'a.tar'), 'w') as tar:
            info = tarfile.TarInfo('n.txt')
            info.size = 3
            tar.addfile(info, io.BytesIO(b'hi\n'))
        self.local = make_local({'protected_dirs': ['lake-data']})
        self.addCleanup(shutil.rmtree, self.local, True)
        self.temp = tempfile.mkdtemp(prefix='akit-tmp-')
        self.addCleanup(shutil.rmtree, self.temp, True)

    def decide(self, command, env=None):
        decision, out = bash(command, cwd=self.work, local=self.local, env=dict({'TMPDIR': self.temp}, **(env or {})))
        return decision, (out['hookSpecificOutput']['permissionDecisionReason'] if out else '')

    def test_the_common_forms_are_resolved_and_pass(self):
        for command in RESOLVED:
            with self.subTest(command=command):
                self.assertEqual(self.decide(command), (None, ''))

    def test_a_resolved_target_in_a_protected_folder_keeps_the_protected_message(self):
        for command in PROTECTED:
            with self.subTest(command=command):
                decision, why = self.decide(command)
                self.assertEqual(decision, 'deny')
                self.assertIn(LAKE, why)
        decision, why = self.decide('mkdir -p "$TMPDIR/x"', {'TMPDIR': os.path.join(self.work, 'lake-data')})
        self.assertEqual((decision, LAKE in why), ('deny', True))

    def test_a_target_it_cannot_place_is_named_in_its_own_message(self):
        for command, operand in UNPLACED.items():
            with self.subTest(command=command):
                decision, why = self.decide(command)
                self.assertEqual(decision, 'deny')
                self.assertNotIn(LAKE, why)
                self.assertIn('cannot tell where "%s" points' % operand, why)
                self.assertIn('literal path', why)

    def test_a_variable_from_mktemp_is_known_only_while_its_and_chain_runs(self):
        decision, why = self.decide('d=$(mktemp -d) && touch "$d/a"; touch "$d/b"')
        self.assertEqual(decision, 'deny')
        self.assertIn('"$d/b"', why)
        self.assertEqual(self.decide('d=$(mktemp -d) || touch "$d/a"')[0], 'deny')
        self.assertEqual(self.decide('TMPDIR=/elsewhere; d=$(mktemp -d) && touch "$d/a"')[0], 'deny')


if __name__ == '__main__':
    unittest.main()
