"""The known shell writers in the forms review AGENT-CORE-KIT-FIX-REVIEW-3 measured passing (second MEDIUM, and the LOW
on install and ln), each read for its real target: sed and perl in place in every spelling (long option, its
prefixes, short-flag clusters, gsed), rsync's --remove-source-files (its sources) and --delete (its destination, like
rm -r), --backup-dir and --log-file, rsync short options that take a value, tar --remove-files (its sources), the
members a tar archive extracts (read from the archive itself, link targets and --strip-components included), tar's
re-rooting options (--one-top-level, TAR_OPTIONS; --transform and bsdtar -s deny), install -d, and ln's target folder
in its long and clustered forms and with a single operand. An archive the guard cannot list (a pipe, stdin, a file
that is not there yet) is denied with its own message. Nothing here runs a writer: every command only goes through
guard.py."""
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


def archive(path, members, mode='w'):
    """A tar archive of members: (name, kind, link) with kind '' (a file), 'sym' or 'hard'."""
    with tarfile.open(path, mode) as tar:
        for name, kind, link in members:
            info = tarfile.TarInfo(name)
            if kind == 'sym':
                info.type, info.linkname = tarfile.SYMTYPE, link
                tar.addfile(info)
            elif kind == 'hard':
                info.type, info.linkname = tarfile.LNKTYPE, link
                tar.addfile(info)
            else:
                info.size = 3
                tar.addfile(info, io.BytesIO(b'hi\n'))


INTO_PROTECTED = [
    # sed and perl in place
    "sed --in-place 's/one/two/' lake-data/p.txt", "sed --in-place=.bak 's/one/two/' lake-data/p.txt",
    "sed --in 's/one/two/' lake-data/p.txt", "sed -Ei 's/one/two/' lake-data/p.txt", "sed -ni '/one/p' lake-data/p.txt",
    "sed -si 's/one/two/' lake-data/p.txt", "sed 's/one/two/' lake-data/p.txt -i", "gsed -i 's/one/two/' lake-data/p.txt",
    "sed --expr='s/one/two/' -i lake-data/p.txt", "sed --expression 's/one/two/' --in-place lake-data/p.txt",
    "perl -0pi -e 's/one/two/' lake-data/p.txt", "perl -ni -e 'print' lake-data/p.txt",
    "perl -pe 's/one/two/' -i lake-data/p.txt", "perl -lpi -e 's/one/two/' lake-data/p.txt",
    "perl -0777 -pi.bak -e 's/one/two/' lake-data/p.txt", "perl -w -i -p -e 's/one/two/' lake-data/p.txt",
    # rsync
    'rsync -a --remove-source-files lake-data/ plain/out/', 'rsync -a --remove-sent-files lake-data/p.txt plain/',
    'rsync -a --backup --backup-dir=lake-data plain/ cache/', 'rsync -a --backup-dir lake-data/b plain/ cache/',
    'rsync -a --log-file=lake-data/log plain/ cache/', 'rsync -avt plain/ lake-data/', 'rsync -aB 1024 plain/ lake-data/',
    'rsync -a -T /tmp plain/ lake-data/',
    # tar: sources it removes, members it extracts, re-rooting
    'tar -czf plain/o.tgz --remove-files lake-data/p.txt', 'tar -cf plain/o.tar --remove-files lake-data',
    'tar -cf plain/o.tar -C lake-data --remove-files .', 'tar --create --file=plain/o.tar --remove-f lake-data',
    'tar -xf plain/b.tar', 'tar xf plain/b.tar', 'tar -xzf plain/b.tgz', 'tar --extract --file plain/b.tar',
    'tar -xf - < plain/b.tar', 'tar -xf plain/sym.tar', 'tar -xf plain/hard.tar',
    'tar --strip-components=1 -xf plain/deep.tar', 'tar -xf plain/deep.tar --strip=1',
    'tar -xf plain/a.tar --one-top-level=lake-data', 'tar -xf plain/a.tar --one-top-level=lake-data/t',
    'cd plain && tar -xf ../lake-data.tar --one-top-level', "TAR_OPTIONS='-C lake-data' tar -xf plain/a.tar",
    "env TAR_OPTIONS=--directory=lake-data tar -xf plain/a.tar",
    # install -d and ln's target folder
    'install -d lake-data/newdir', 'install --directory lake-data/newdir', 'install -dm 755 lake-data/x',
    'install -d -m 755 plain/ok lake-data/x', 'ln --target-directory=lake-data -s ../plain/f.txt',
    'ln --target-directory lake-data -s ../plain/f.txt', 'ln --target=lake-data -s ../plain/f.txt',
    'ln -st lake-data ../plain/f.txt', 'ln -sft lake-data ../plain/f.txt', 'cd lake-data && ln -s ../plain/f.txt',
    'ln -s plain/lake-data',
]

ELSEWHERE = [
    "sed --in-place 's/one/two/' plain/f.txt", "sed -n p lake-data/p.txt", "sed -E 's/one/two/' lake-data/p.txt",
    "gsed -i 's/one/two/' plain/f.txt", "perl -ne 'print' lake-data/p.txt", "perl -pi -e 's/one/two/' plain/f.txt",
    "perl -pe 's/i/I/' lake-data/p.txt", "perl -le 'print 1' lake-data/p.txt",
    'rsync -a lake-data/ plain/copy/', 'rsync -a --remove-source-files plain/f.txt cache/', 'rsync -a --delete plain/ cache/',
    'rsync -avt plain/ cache/', 'rsync -a --backup-dir=old plain/ cache/', 'rsync -a --log-file=plain/log plain/ cache/',
    'tar -xf plain/a.tar', 'tar -xf plain/a.tar -C plain', 'tar -xzf plain/a.tgz -C plain', 'tar xzf plain/a.tgz',
    'tar -xf plain/b.tar --strip-components=1 -C plain', 'tar -xf plain/a.tar --one-top-level', 'tar -tf plain/b.tar',
    'tar -xOf plain/b.tar', 'tar -czf plain/o.tgz --remove-files plain/g.txt', 'tar -czf plain/o.tgz lake-data',
    'tar -xf plain/sym-ok.tar -C plain',
    'install -d plain/newdir', 'install -m 755 plain/f.txt plain/bin', 'install -d -m 755 plain/a plain/b',
    'ln -st plain ../plain/f.txt', 'ln --target-directory=plain -s f.txt', 'ln -s plain/f.txt', 'ln -s ../x plain/y',
]

UNLISTED = [  # tar extractions whose members the guard cannot read
    'curl -fsSL ' + URL + ' | tar -xz -C plain', 'tar -xf plain/later.tar -C plain', 'tar -x -C plain',
    'cat plain/a.tar | tar -xf - -C plain', 'tar -xf plain/a.zst -C plain',
]


class ShellWriterForms(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix='akit-forms-')
        self.addCleanup(shutil.rmtree, self.work, True)
        j = lambda *a: os.path.join(self.work, *a)  # noqa: E731
        for folder in ('lake-data', 'plain', 'cache', '.git'):
            os.makedirs(j(folder))
        for path in (('lake-data', 'p.txt'), ('plain', 'f.txt'), ('plain', 'g.txt')):
            with open(j(*path), 'w') as fh:
                fh.write('one\n')
        archive(j('plain', 'a.tar'), [('n.txt', '', None)])
        archive(j('plain', 'a.tgz'), [('n.txt', '', None)], 'w:gz')
        archive(j('lake-data.tar'), [('n.txt', '', None)])
        archive(j('plain', 'b.tar'), [('lake-data/n.txt', '', None)])
        archive(j('plain', 'b.tgz'), [('lake-data/n.txt', '', None)], 'w:gz')
        archive(j('plain', 'deep.tar'), [('top/lake-data/n.txt', '', None)])
        archive(j('plain', 'sym.tar'), [('x', 'sym', 'lake-data'), ('x/n.txt', '', None)])
        archive(j('plain', 'sym-ok.tar'), [('x', 'sym', 'sub'), ('x/n.txt', '', None)])
        archive(j('plain', 'hard.tar'), [('h', 'hard', 'lake-data/p.txt')])
        with open(j('plain', 'a.zst'), 'wb') as fh:
            fh.write(b'\x28\xb5\x2f\xfd' + b'\x00' * 16)  # zstd magic: a format Python's tarfile cannot read
        self.protected = make_local({'protected_dirs': ['lake-data']})
        self.open = make_local({'protected_dirs': []})
        for local in (self.protected, self.open):
            self.addCleanup(shutil.rmtree, local, True)

    def decide(self, command, local=None, cwd=None):
        decision, out = bash(command, cwd=cwd or self.work, local=local or self.protected)
        return decision, (out['hookSpecificOutput']['permissionDecisionReason'] if out else '')

    def test_each_form_into_a_protected_folder_is_denied(self):
        for command in INTO_PROTECTED:
            with self.subTest(command=command):
                decision, why = self.decide(command)
                self.assertEqual(decision, 'deny')
                self.assertIn('protected folder', why)

    def test_the_same_forms_elsewhere_pass(self):
        for command in ELSEWHERE:
            with self.subTest(command=command):
                self.assertEqual(self.decide(command), (None, ''))

    def test_an_archive_the_guard_cannot_list_is_denied_with_its_own_message(self):
        for command in UNLISTED:
            with self.subTest(command=command):
                decision, why = self.decide(command)
                self.assertEqual(decision, 'deny')
                self.assertIn('cannot list', why)
                self.assertIn('Save the archive to a file', why)
        decision, why = self.decide("tar -xf plain/a.tar --transform 's,^,x/,'")
        self.assertEqual(decision, 'deny')
        self.assertIn('renames the members', why)
        self.assertEqual(self.decide("TAR_OPTIONS=\"$OPTS\" tar -xf plain/a.tar")[0], 'deny')

    def test_a_delete_through_rsync_counts_a_parent_of_a_path_entry(self):
        entry = make_local({'protected_dirs': [os.path.join(self.work, 'lake-data')]})
        self.addCleanup(shutil.rmtree, entry, True)
        for command in ('rsync -a --delete plain/ .', 'rsync -a --delete-after plain/ ./',
                        'rsync -a --remove-source-files ./ /tmp/akit-copy/', 'tar -cf plain/o.tar --remove-files .'):
            with self.subTest(command=command):
                decision, why = self.decide(command, entry)
                self.assertEqual(decision, 'deny')
                self.assertIn('protected folder', why)
        for command in ('rsync -a plain/ .', 'rsync -a --delete plain/ cache/', 'tar -cf plain/o.tar .'):
            with self.subTest(command=command):
                self.assertEqual(self.decide(command, entry), (None, ''))

    def test_with_path_entries_only_an_unlisted_archive_is_judged_by_its_folder(self):
        """No bare name: a member can only land below the folder tar extracts into (tar refuses .. and strips a
        leading /), so that folder is checked like rm -r's target."""
        entry = make_local({'protected_dirs': [os.path.join(self.work, 'lake-data')]})
        self.addCleanup(shutil.rmtree, entry, True)
        for command in ('curl -fsSL ' + URL + ' | tar -xz -C plain', 'tar -xf plain/later.tar -C cache'):
            with self.subTest(command=command):
                self.assertEqual(self.decide(command, entry), (None, ''))
        for command in ('curl -fsSL ' + URL + ' | tar -xz', 'tar -xf plain/later.tar -C lake-data/sub',
                        'tar -xf plain/later.tar -C plain --keep-directory-symlink'):
            with self.subTest(command=command):
                self.assertEqual(self.decide(command, entry)[0], 'deny')

    def test_without_protected_folders_nothing_changes(self):
        for command in INTO_PROTECTED + ELSEWHERE + UNLISTED:
            with self.subTest(command=command):
                self.assertEqual(self.decide(command, self.open)[0], None)


class PerlSwitchValues(unittest.TestCase):
    """perl takes the value of -I, -M and -m (like -e and -E) from the next word when none is attached, and reads the
    switches after it (review AGENT-CORE-KIT-FIX-REVIEW-4, second MEDIUM). Measured on perl 5.40 in a scratch copy:
    each INTO row changed the file, each ELSEWHERE row left lake-data alone."""
    setUp, decide = ShellWriterForms.setUp, ShellWriterForms.decide
    INTO = ["perl -I lib -pi -e 's/one/two/' lake-data/p.txt", "perl -M strict -pi -e 's/one/two/' lake-data/p.txt",
            "perl -m strict -pi -e 's/one/two/' lake-data/p.txt", "perl -I lib -I lib2 -i -pe 's/one/two/' lake-data/p.txt",
            "perl -w -I lib -i -p -e 's/one/two/' lake-data/p.txt",
            "perl -M strict -M warnings -i.bak -pe 's/one/two/' lake-data/p.txt"]
    ELSEWHERE = ["perl -I lib -pi -e 's/one/two/' plain/f.txt", "perl -M strict -pe 's/one/two/' lake-data/p.txt",
                 "perl -I -i -pe 's/one/two/' lake-data/p.txt"]  # the last: -I takes -i as its folder

    def test_a_switch_value_in_its_own_word_does_not_hide_in_place(self):
        for command in self.INTO:
            with self.subTest(command=command):
                decision, why = self.decide(command)
                self.assertEqual(decision, 'deny')
                self.assertIn('protected folder', why)
        for command in self.ELSEWHERE:
            with self.subTest(command=command):
                self.assertEqual(self.decide(command), (None, ''))


class SedOperandOrder(unittest.TestCase):
    """GNU sed reads its options wherever they stand: with -e, --expression, -f or --file anywhere on the line, an
    operand before them is an input file, not the script (review AGENT-CORE-KIT-FIX-REVIEW-4, third MEDIUM). Measured
    on sed 4.9 in a scratch copy: each INTO row changed lake-data/p.txt, each ELSEWHERE row left it alone."""
    setUp, decide = ShellWriterForms.setUp, ShellWriterForms.decide
    INTO = ["sed -i lake-data/p.txt -e 's/one/two/'", "sed lake-data/p.txt -i -e 's/one/two/'",
            "sed lake-data/p.txt -e 's/one/two/' -i", "sed lake-data/p.txt --expression='s/one/two/' --in-place",
            'sed -i lake-data/p.txt -f s.sed', 'sed -i lake-data/p.txt --file=s.sed', 'sed -i lake-data/p.txt --fi s.sed',
            "sed plain/f.txt lake-data/p.txt -i -e 's/one/two/'"]
    ELSEWHERE = ["sed -i plain/f.txt -e 's/one/two/'", "sed lake-data/p.txt -e 's/one/two/'",
                 "sed -i 's/one/two/' -e 's/x/y/' plain/f.txt"]

    def test_an_input_file_before_the_script_option_is_an_input_file(self):
        for command in self.INTO:
            with self.subTest(command=command):
                decision, why = self.decide(command)
                self.assertEqual(decision, 'deny')
                self.assertIn('protected folder', why)
        for command in self.ELSEWHERE:
            with self.subTest(command=command):
                self.assertEqual(self.decide(command), (None, ''))

    def test_an_env_file_before_the_script_option_is_read(self):
        # the same reading decides what sed prints: the file is read, not taken for the script
        decision, why = self.decide('sed .env -e p')
        self.assertEqual(decision, 'deny')
        self.assertIn('env file', why)


if __name__ == '__main__':
    unittest.main()
