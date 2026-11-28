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


# Ways a command changes a variable that the guard cannot follow (review AGENT-CORE-KIT-FIX-REVIEW-4, fourth MEDIUM):
# from that point the variable is unresolved, never its earlier value. V stands for the variable.
SETTERS = {
    '. file': '. ./setenv.sh', 'source file': 'source ./setenv.sh', 'set -a; . file': 'set -a; . ./setenv.sh',
    'command .': 'command . ./setenv.sh', 'builtin source': 'builtin source ./setenv.sh',
    'source /dev/stdin': 'source /dev/stdin <<< V=lake-data', '+=': 'V+=/../lake-data',
    'export +=': 'export V+=/../lake-data', 'declare +=': 'declare V+=/../lake-data',
    'mapfile': 'mapfile -t V < plain/list', 'readarray': 'readarray -t V < plain/list',
    'mapfile -d': 'mapfile -d "" -t V < plain/list', 'eval of a substitution': 'eval "$(cat plain/dotenv)"',
    'eval of a variable': 'eval "$CODE"',
}


class SettersTheGuardCannotFollow(unittest.TestCase):
    decide = UnresolvedTargets.decide

    def setUp(self):
        UnresolvedTargets.setUp(self)
        lake = os.path.join(self.work, 'lake-data')
        with open(os.path.join(self.work, 'setenv.sh'), 'w') as fh:
            fh.write('TMPDIR=%s\nHOME=%s\nd=%s\n' % (lake, lake, lake))
        with open(os.path.join(self.work, 'plain', 'dotenv'), 'w') as fh:
            fh.write('TMPDIR=%s\n' % lake)
        with open(os.path.join(self.work, 'plain', 'list'), 'w') as fh:
            fh.write(lake + '\n')

    def unplaced(self, command, env=None):
        with self.subTest(command=command):
            decision, why = self.decide(command, env)
            self.assertEqual(decision, 'deny')
            self.assertNotIn(LAKE, why)
            self.assertIn('cannot tell where', why)

    def test_tmpdir_changed_by_the_command_is_unresolved(self):
        for setter in SETTERS.values():
            self.unplaced('%s; mkdir -p "$TMPDIR/x"' % setter.replace('V', 'TMPDIR'))
            self.unplaced('%s && touch "$TMPDIR/x"' % setter.replace('V', 'TMPDIR'))

    def test_home_changed_by_the_command_is_unresolved(self):
        for setter in SETTERS.values():
            self.unplaced('%s; mkdir -p "$HOME/x"' % setter.replace('V', 'HOME'), {'HOME': self.temp})

    def test_a_mktemp_variable_changed_by_the_command_is_unresolved(self):
        for setter in SETTERS.values():
            if setter.startswith('set -a'):
                continue  # its ; ends the && chain, which already forgets d
            self.unplaced('d=$(mktemp -d) && %s && touch "$d/n"' % setter.replace('V', 'd'))

    def test_a_program_a_sourced_file_can_define_is_not_computed(self):
        # the file can define mktemp, git or pwd as a function, or change PATH
        for command in ('. ./setenv.sh && cd "$(mktemp -d)" && touch x', 'source ./setenv.sh; mkdir -p "$(pwd)/x"',
                        'eval "$CODE"; cd "$(git rev-parse --show-toplevel)" && touch x'):
            self.unplaced(command)

    def test_a_recursive_delete_in_such_a_tmpdir_is_not_a_temp_delete(self):
        for setter in SETTERS.values():
            command = '%s; rm -rf "$TMPDIR/sub"' % setter.replace('V', 'TMPDIR')
            with self.subTest(command=command):
                decision, out = bash(command, cwd=self.work, local=self.local, env={'TMPDIR': self.temp})
                self.assertIn(decision, ('deny', 'allow'))
                if decision == 'allow':  # rewritten to the trash, never run as typed
                    self.assertIn('trash.py', out['hookSpecificOutput']['updatedInput']['command'])

    def test_an_append_in_front_of_a_command_is_an_assignment(self):
        # bash reads NAME+=value wherever it reads NAME=value; in front of a command it hid the command itself
        for command in ('X+=1 touch lake-data/x', 'X+=1 rm -rf lake-data', 'env X+=1 touch lake-data/x',
                        'TMPDIR+=/x touch lake-data/x'):
            with self.subTest(command=command):
                decision, why = self.decide(command)
                self.assertEqual(decision, 'deny')
                self.assertIn(LAKE, why)
        self.assertEqual(self.decide('X+=1 touch plain/x'), (None, ''))
        # the command sees the appended value, which the guard does not follow (measured: GNU tar extracts into lake-data)
        self.assertEqual(self.decide("TAR_OPTIONS+=' -C lake-data' tar -xf plain/a.tar")[0], 'deny')

    def test_a_readonly_append_keeps_the_variable_unresolved(self):
        self.unplaced('readonly TMPDIR+=/../lake-data; TMPDIR=%s; mkdir -p "$TMPDIR/x"' % self.temp)

    def test_setters_the_guard_follows_still_resolve(self):
        for command in ('true; mkdir -p "$TMPDIR/x"', 'TMPDIR=%s/plain; mkdir -p "$TMPDIR/x"' % self.work,
                        'cat plain/list; mkdir -p "$TMPDIR/x"', 'd=$(mktemp -d) && echo hi && touch "$d/n"'):
            with self.subTest(command=command):
                self.assertEqual(self.decide(command), (None, ''))
        decision, why = self.decide('mapfile -t TMPDIR < plain/list; TMPDIR=%s/lake-data; mkdir -p "$TMPDIR/x"' % self.work)
        self.assertEqual((decision, LAKE in why), ('deny', True))  # a literal assignment after it is known again


if __name__ == '__main__':
    unittest.main()
