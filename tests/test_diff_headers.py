"""git apply and patch(1) diffs are read the way the applier reads their file headers (review AGENT-CORE-KIT-FIX-REVIEW-3,
first MEDIUM): a name in git's C-quoted form, which `git diff` prints by default for a non-ASCII name, is decoded, so a
diff into a protected folder with an umlaut in its name is denied; and the -p depth actually given (patch -pN, git
apply -pN, git apply's default -p1) is honoured instead of every depth, so a path entry <proj>/data no longer refuses
a diff that only touches src/data. Nothing here applies a diff: every command only goes through guard.py."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import bash, make_local  # noqa: E402

U = '--- {0}\n+++ {1}\n@@ -1 +1 @@\n-one\n+two\n'


def git_diff(old, new, header=True):
    """A one-hunk diff as git writes it; old and new are the header names exactly as they appear (quoted or not)."""
    head = 'diff --git %s %s\n' % (old, new) if header else ''
    return head + U.format(old, new)


class QuotedHeaders(unittest.TestCase):
    NAME = 'Kundendaten-Zürich'
    QUOTED = '"%s/Kundendaten-Z\\303\\274rich/p.txt"'  # git diff's own spelling of the name (core.quotePath)

    def setUp(self):
        self.work = tempfile.mkdtemp(prefix='akit-quoted-')
        self.addCleanup(shutil.rmtree, self.work, True)
        for folder in (self.NAME, 'Frei-Zürich', '.git'):
            os.makedirs(os.path.join(self.work, folder))
        with open(os.path.join(self.work, 'x.diff'), 'w', encoding='utf-8') as fh:
            fh.write(git_diff(self.QUOTED % 'a', self.QUOTED % 'b'))
        with open(os.path.join(self.work, 'free.diff'), 'w', encoding='utf-8') as fh:
            fh.write(git_diff('"a/Frei-Z\\303\\274rich/p.txt"', '"b/Frei-Z\\303\\274rich/p.txt"'))
        with open(os.path.join(self.work, 'plain.diff'), 'w', encoding='utf-8') as fh:
            fh.write(git_diff('a/%s/p.txt' % self.NAME, 'b/%s/p.txt' % self.NAME))
        self.local = make_local({'protected_dirs': [self.NAME]})
        self.addCleanup(shutil.rmtree, self.local, True)

    def decide(self, command):
        d, out = bash(command, cwd=self.work, local=self.local)
        return d, (out['hookSpecificOutput']['permissionDecisionReason'] if out else '')

    def test_a_quoted_header_into_a_protected_folder_is_denied(self):
        body = git_diff(self.QUOTED % 'a', self.QUOTED % 'b')
        for command in ('git apply x.diff', 'patch -p1 < x.diff', 'patch -p1 -i x.diff', 'git apply -R x.diff',
                        "git apply <<'EOF'\n" + body + 'EOF', "patch -p1 <<'EOF'\n" + body + 'EOF',
                        'git apply plain.diff'):
            with self.subTest(command=command):
                d, why = self.decide(command)
                self.assertEqual(d, 'deny')
                self.assertIn('protected folder', why)

    def test_each_quoted_form_is_decoded(self):
        for header in ('"b/Kundendaten-Z\\303\\274rich/p.txt"', '"b/Kundendaten-Z\\303\\274rich/p.txt"\t2026-11-28',
                       '"b/Kundendaten-Z\\303\\274rich/sub dir/p.txt"', '"b/Kundendaten-Z\\303\\274rich/q\\"uote"',
                       '"b/Kundendaten-Z\\303\\274rich/tab\\there"'):
            with self.subTest(header=header):
                text = '--- /dev/null\n+++ %s\n@@ -0,0 +1 @@\n+x\n' % header
                self.assertEqual(self.decide("patch -p1 <<'EOF'\n" + text + 'EOF')[0], 'deny')

    def test_a_quoted_header_elsewhere_passes(self):
        for command in ('git apply free.diff', 'patch -p1 < free.diff'):
            with self.subTest(command=command):
                self.assertEqual(self.decide(command), (None, ''))


class StripDepth(unittest.TestCase):
    """A path entry <proj>/data, and a repo whose own src/data must stay writable."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='akit-strip-')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.proj = os.path.join(self.tmp, 'proj')
        for folder in ('data', os.path.join('src', 'data'), '.git'):
            os.makedirs(os.path.join(self.proj, folder))
        files = {
            'fix.diff': git_diff('a/src/data/loader.py', 'b/src/data/loader.py'),
            'fix0.diff': U.format('src/data/loader.py', 'src/data/loader.py'),
            'deep.diff': git_diff('a/x/data/loader.py', 'b/x/data/loader.py'),
            'move.diff': ('diff --git a/src/data/a.py b/data/a.py\nsimilarity index 100%\n'
                          'rename from src/data/a.py\nrename to data/a.py\n'),
        }
        for name, text in files.items():
            with open(os.path.join(self.proj, name), 'w') as fh:
                fh.write(text)
        self.local = make_local({'protected_dirs': [os.path.join(self.proj, 'data')]})
        self.addCleanup(shutil.rmtree, self.local, True)

    def decide(self, command):
        d, out = bash(command, cwd=self.proj, local=self.local)
        return d, (out['hookSpecificOutput']['permissionDecisionReason'] if out else '')

    def test_the_depth_given_is_the_one_read(self):
        for command in ('git apply fix.diff', 'git apply -p1 fix.diff', 'git apply -p 1 fix.diff', 'git apply -v -p1 fix.diff',
                        'patch -p1 < fix.diff', 'patch --strip=1 < fix.diff', 'patch --strip 1 < fix.diff',
                        'patch -p0 < fix0.diff', 'git apply -p0 fix0.diff', 'patch < fix.diff',
                        'git apply -p3 deep.diff'):
            with self.subTest(command=command):
                self.assertEqual(self.decide(command), (None, ''))

    def test_a_depth_that_lands_in_the_path_entry_is_denied(self):
        for command in ('git apply fix0.diff', 'git apply -p2 fix.diff', 'git apply -p 2 fix.diff', 'patch -p2 < fix.diff',
                        'patch --strip=2 -i fix.diff', 'patch -p1 < fix0.diff', 'patch -p2 < deep.diff',
                        'git apply -p2 deep.diff', 'git apply deep.diff -p2', 'git apply move.diff', 'patch -p1 < move.diff',
                        'patch -p"$N" < fix.diff'):
            with self.subTest(command=command):
                d, why = self.decide(command)
                self.assertEqual(d, 'deny')
                self.assertIn('protected folder', why)


class SlashRuns(unittest.TestCase):
    """A run of slashes in a header (review AGENT-CORE-KIT-FIX-REVIEW-4, first MEDIUM): git apply -p<n> counts every
    slash as one folder and squashes what is left (git's apply.c), GNU patch counts a run once. Each reading below was
    measured with git 2.47 and GNU patch 2.8 on a scratch copy: a path entry <work>/proj/data, the diffs in <work>."""

    HEADS = {'s1': 'a//proj/data/p.txt', 's2': 'a//proj//data//p.txt', 's3': 'a///proj/data/p.txt',
             's4': 'x//proj/data/p.txt', 's5': 'x/y//proj/data/p.txt', 's7': 'x//y/proj/data/p.txt'}

    def setUp(self):
        self.work = tempfile.mkdtemp(prefix='akit-slash-')
        self.addCleanup(shutil.rmtree, self.work, True)
        for folder in ('proj/data', 'data', 'x', '.git'):
            os.makedirs(os.path.join(self.work, folder))
        files = {'d1.diff': U.format('a//data/p.txt', 'b//data/p.txt'),
                 'rn.diff': ('diff --git a/x/free.txt b/x/free.txt\nsimilarity index 100%\n'
                             'rename from y//x/free.txt\nrename to y//proj/data/moved.txt\n')}
        for tag, name in self.HEADS.items():
            other = 'b' + name[1:] if name.startswith('a/') else name
            files[tag + '.diff'] = U.format(name, other)
            files[tag + 'g.diff'] = git_diff(name, other)
            files[tag + 'q.diff'] = U.format('"%s"' % name, '"%s"' % other)
        for name, text in files.items():
            with open(os.path.join(self.work, name), 'w') as fh:
                fh.write(text)
        self.local = make_local({'protected_dirs': [os.path.join(self.work, 'proj', 'data')]})
        self.addCleanup(shutil.rmtree, self.local, True)

    def decide(self, command):
        d, out = bash(command, cwd=self.work, local=self.local)
        return d, (out['hookSpecificOutput']['permissionDecisionReason'] if out else '')

    def test_git_apply_counts_every_slash(self):
        commands = ['git apply -p%d %s%s.diff' % (depth, tag, form) for tag, depth in (
            ('s1', 2), ('s2', 2), ('s3', 3), ('s4', 2), ('s5', 3), ('s7', 3)) for form in ('', 'g', 'q')]
        commands += ['git apply -p 2 s2.diff', 'git apply -vp2 s2.diff', 'git apply -C1 -p2 s2.diff',
                     'git apply -p1 -p2 s2g.diff', 'git apply -p3 rn.diff', 'git apply --directory=proj -p1 d1.diff',
                     'git apply --directory proj/ -p1 d1.diff']
        for command in commands:
            with self.subTest(command=command):
                d, why = self.decide(command)
                self.assertEqual(d, 'deny')
                self.assertIn('protected folder', why)

    def test_a_reading_that_git_does_not_open_passes(self):
        # -p1 leaves /proj/data/p.txt, a name git apply refuses; -p3 opens data/p.txt; -p2 of the rename opens /x/free.txt
        for command in ('git apply -p1 s1.diff', 'git apply -p3 s1.diff', 'git apply -p4 s2.diff', 'git apply -p2 rn.diff'):
            with self.subTest(command=command):
                self.assertEqual(self.decide(command), (None, ''))

    def test_gnu_patch_keeps_its_own_rule(self):
        for command in ('patch -p1 -i s1.diff', 'patch -p1 < s2.diff', 'patch -p1 -i s3q.diff', 'patch -p1 -i s4.diff'):
            with self.subTest(command=command):
                self.assertEqual(self.decide(command)[0], 'deny')
        for command in ('patch -p2 -i s1.diff', 'patch -p2 < s2.diff', 'patch -p2 -i s4.diff'):
            with self.subTest(command=command):
                self.assertEqual(self.decide(command), (None, ''))


if __name__ == '__main__':
    unittest.main()
