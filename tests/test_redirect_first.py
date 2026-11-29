"""A redirection written before the command word no longer hides the command (review AGENT-CORE-KIT-FIX-REVIEW-5, its
MEDIUM by reach; ops D-2537): bash takes a redirection out of the word list wherever it stands, so
`2>/dev/null git reset --hard` is `git reset --hard 2>/dev/null` and is judged exactly like it, by every rule. The
redirection targets are still judged by the redirect rules. Nothing here runs a command: each one only goes through
guard.py."""
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import bash, make_local  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures')
WORK = '/work/project'  # a working folder that does not exist, as in test_false_positives
RESERVED = {'for', 'if', 'while', 'until', 'case', 'select', 'function', 'time', '!', '{', '(', '[[', 'then', 'do'}
FORMS = ['2>/dev/null %s', '>/dev/null %s', '>>/dev/null %s', '</dev/null %s', '&>/dev/null %s', '2>&1 %s', '1>&2 %s',
         '<<<x %s', '2>/dev/null >/dev/null %s', "<<'EOF' %s\nx\nEOF"]
FAMILIES = {  # one deny row of each rule family the review found blinded, as guard_deny.txt spells it
    'force_main': 'git push --force origin main', 'reset': 'git reset --hard', 'discard': 'git checkout -- .',
    'stage': 'git add -A', 'api_merge': 'gh api repos/o/r/pulls/1/merge -X PUT', 'env': 'cat .env',
    'sql': 'psql -c "DROP TABLE users"', 'lake': 'touch lake-data/x', 'rm': 'rm -rf src && true', 'cp': 'cp a.csv lake-data/',
}


def deny_rows():
    rows = []
    with open(os.path.join(FIXTURES, 'guard_deny.txt'), encoding='utf-8') as fh:
        for line in fh:
            line = line.rstrip('\n')
            if not line.strip() or line.lstrip().startswith('#'):
                continue
            key, cmd = line.split('|', 1)
            first = cmd.split()[0] if cmd.split() else ''
            if first in RESERVED or '=' in first or not first[:1].isalpha():
                continue  # a reserved word cannot follow a redirection; an assignment row has its own word order
            rows.append((key, cmd))
    return rows


def reason(out):
    return out['hookSpecificOutput'].get('permissionDecisionReason', '') if out else ''


def glued_rows(kind, name='redirect_glued.txt'):
    """The rows of one kind in a fixture file of <kind>|<text> rows (redirect_glued.txt by default: a redirection
    glued to a control operator)."""
    rows = []
    with open(os.path.join(FIXTURES, name), encoding='utf-8') as fh:
        for line in fh:
            line = line.rstrip('\n')
            if line.strip() and not line.startswith('#') and line.split('|', 1)[0] == kind:
                rows.append(line.split('|', 1)[1].replace('\\n', '\n'))
    return rows


def glued_forms():
    forms = [lambda cmd, form=form: form % cmd for form in glued_rows('form')]
    return forms + [lambda cmd, form=form: 'bash -c ' + shlex.quote(form % cmd) for form in glued_rows('nested')]


class RedirectFirst(unittest.TestCase):
    def same_as_plain(self, plain, written, cwd=WORK, local=None):
        want, got = bash(plain, cwd=cwd, local=local), bash(written, cwd=cwd, local=local)
        self.assertEqual(got[0], want[0], written)
        self.assertEqual(reason(got[1]), reason(want[1]), written)

    def test_every_deny_row_is_denied_alike_behind_a_redirection(self):
        rows = deny_rows()
        self.assertGreaterEqual(len(rows), 150)
        for key, cmd in rows:
            with self.subTest(key=key, cmd=cmd):
                self.assertEqual(bash(cmd, cwd=WORK)[0], 'deny')
                self.same_as_plain(cmd, '2>/dev/null ' + cmd)

    def test_each_redirection_form_in_front_of_each_rule_family(self):
        for key, cmd in FAMILIES.items():
            self.assertEqual(bash(cmd, cwd=WORK)[0], 'deny', cmd)
            for form in FORMS:
                with self.subTest(key=key, form=form):
                    self.same_as_plain(cmd, form % cmd)

    def test_a_redirection_inside_groups_chains_wrappers_and_nested_shells(self):
        for written in ('{ 2>/dev/null git reset --hard; }', 'true && 2>/dev/null git reset --hard',
                        "bash -c '2>/dev/null git reset --hard'", '2>/dev/null env git reset --hard',
                        'env 2>/dev/null git reset --hard', 'sudo 2>/dev/null git reset --hard',
                        '2>/dev/null git 2>/dev/null reset --hard', 'X=1 2>/dev/null git reset --hard',
                        '2>/dev/null X=1 git reset --hard', 'echo x | 2>/dev/null git reset --hard'):
            with self.subTest(cmd=written):
                self.same_as_plain('git reset --hard', written)

    def test_every_deny_row_is_denied_alike_behind_a_glued_redirection(self):
        # review 6: shlex returns `;>`, `&&<`, `|>` or `(>` as one word, so the redirection hid the command again
        rows, forms = deny_rows(), glued_forms()
        self.assertGreaterEqual(len(forms), 12)
        for k, (key, cmd) in enumerate(rows):
            written = forms[k % len(forms)](cmd)  # each row behind one of the glued spellings, in turn
            with self.subTest(key=key, cmd=written):
                self.same_as_plain(cmd, written)

    def test_each_glued_redirection_in_front_of_each_rule_family(self):
        for key, cmd in FAMILIES.items():
            for form in glued_forms():
                written = form(cmd)
                with self.subTest(key=key, cmd=written):
                    self.same_as_plain(cmd, written)

    def test_a_glued_write_redirection_is_judged_and_a_quoted_run_is_a_word(self):
        rows = glued_rows('write')
        self.assertGreaterEqual(len(rows), 7)
        for written in rows:
            with self.subTest(cmd=written):
                decision, out = bash(written, cwd=WORK)
                self.assertEqual(decision, 'deny')
                self.assertIn('protected folder', reason(out))
        for written in glued_rows('allow'):  # operator characters in quotes are text; a glued write elsewhere is fine
            with self.subTest(cmd=written):
                self.assertEqual(bash(written, cwd=WORK)[0], None)

    def test_a_named_descriptor_is_read_like_a_number_in_front_of_and_behind_the_command(self):
        # review 6: bash's {name}> opens a descriptor and names it; read as a word, it was the command word
        named = 'redirect_named_fd.txt'
        front, behind = glued_rows('front', named), glued_rows('behind', named)
        self.assertGreaterEqual(len(front), 6)
        cp_family = ('cp a.csv lake-data/', 'rsync -a src/ lake-data/', 'scp host:x lake-data/', 'ln -s ~/x lake-data/l',
                     'install -m 644 a.csv lake-data/', 'ditto src lake-data')
        for cmd in list(FAMILIES.values()) + list(cp_family):
            for form in front + behind:
                twin = re.sub(r'\{[^{}]*\}', '3', form)  # the numbered twin: 3 for the {name}
                with self.subTest(cmd=cmd, form=form):
                    self.assertNotEqual(form, twin)
                    self.same_as_plain(twin % cmd, form % cmd)
        for k, (key, cmd) in enumerate(deny_rows()):
            form = front[k % len(front)]  # each deny row behind one of the named spellings, in turn
            with self.subTest(key=key, cmd=form % cmd):
                self.same_as_plain(cmd, form % cmd)

    def test_a_named_descriptor_write_is_judged(self):
        named = 'redirect_named_fd.txt'
        for written in glued_rows('write', named):
            with self.subTest(cmd=written):
                decision, out = bash(written, cwd=WORK)
                self.assertEqual(decision, 'deny')
                self.assertIn('protected folder', reason(out))
        for written in glued_rows('allow', named):
            with self.subTest(cmd=written):
                self.assertEqual(bash(written, cwd=WORK)[0], None)

    def test_a_redirection_is_no_operand_of_cp_rsync_scp_or_ln(self):
        # moved behind the words, or written there, it must not be read as the destination
        for cmd in ('cp a.csv lake-data/', 'rsync -a src/ lake-data/', 'scp host:x lake-data/', 'ln -s ~/x lake-data/link',
                    'install -m 644 a.csv lake-data/', 'ditto src lake-data'):
            for written in (cmd + ' 2>/dev/null', cmd + ' >/dev/null 2>&1', '2>/dev/null ' + cmd):
                with self.subTest(cmd=written):
                    decision, out = bash(written, cwd=WORK)
                    self.assertEqual(decision, 'deny')
                    self.assertIn('protected folder', reason(out))

    def test_a_value_that_only_looks_like_an_operator_is_an_operand_of_cp_rsync_scp_or_ln(self):
        # review 6, a regression of round 6: the operand reader took a variable holding < for a redirection, and the
        # destination behind it with it; only a redirection written in the command line is taken out
        name = 'redirect_operand_values.txt'
        rows = glued_rows('deny', name)
        self.assertGreaterEqual(len(rows), 12)
        for written in rows:
            with self.subTest(cmd=written):
                decision, out = bash(written, cwd=WORK)
                self.assertEqual(decision, 'deny')
                self.assertIn('protected folder', reason(out))
        for written in glued_rows('allow', name):
            with self.subTest(cmd=written):
                self.assertEqual(bash(written, cwd=WORK)[0], None)

    def test_a_quoted_operator_is_a_word_and_is_not_moved(self):
        # review 6's surviving mutant: a quoted < is a file name, so it stays where it stands; moved behind the words
        # with the word after it, it would make the protected source the destination
        for written in ("cp '<' lake-data/p.txt out/", 'cp "<" lake-data/p.txt out/', 'cp \\< lake-data/p.txt out/',
                        "rsync -a '<' lake-data/ out/", "ln -s '<' lake-data/p.txt out/",
                        "install '<' lake-data/p.txt out/"):
            with self.subTest(cmd=written):
                self.assertEqual(bash(written, cwd=WORK)[0], None)

    def test_the_redirection_targets_are_still_judged(self):
        local = make_local({'protected_dirs': ['lake-data']})
        self.addCleanup(shutil.rmtree, local, True)
        for written in ('>lake-data/x git status', '2>lake-data/log git status', '>>lake-data/x echo hi',
                        '&>lake-data/x ls', '2>lake-data/e >/dev/null git log'):
            with self.subTest(cmd=written):
                decision, out = bash(written, cwd=WORK, local=local)
                self.assertEqual(decision, 'deny')
                self.assertIn('protected folder', reason(out))
        for written in ('2>/dev/null git status', '>/dev/null git log', '2>&1 git diff', '>out.log ls'):
            with self.subTest(cmd=written):
                self.assertEqual(bash(written, cwd=WORK, local=local)[0], None)

    def test_a_cd_and_a_diff_behind_a_redirection_are_read(self):
        work = os.path.realpath(tempfile.mkdtemp(prefix='akit-redir-'))
        self.addCleanup(shutil.rmtree, work, True)
        for folder in ('lake-data', 'plain', '.git'):
            os.makedirs(os.path.join(work, folder))
        for name, target in (('in.diff', 'lake-data/p.txt'), ('free.diff', 'plain/p.txt')):
            with open(os.path.join(work, name), 'w') as fh:
                fh.write('--- a/%s\n+++ b/%s\n@@ -1 +1 @@\n-one\n+two\n' % (target, target))
        local = make_local({'protected_dirs': ['lake-data']})
        self.addCleanup(shutil.rmtree, local, True)
        for written in ('2>/dev/null cd lake-data && touch x', '<in.diff git apply', '<in.diff patch -p1',
                        '2>/dev/null <in.diff git apply'):
            with self.subTest(cmd=written):
                decision, out = bash(written, cwd=work, local=local)
                self.assertEqual(decision, 'deny')
                self.assertIn('protected folder', reason(out))
        for written in ('<free.diff git apply', '2>/dev/null cd plain && touch x'):
            with self.subTest(cmd=written):
                self.assertEqual(bash(written, cwd=work, local=local)[0], None)

    def test_a_branch_move_behind_a_redirection_in_a_substitution_is_seen(self):
        repo = os.path.realpath(tempfile.mkdtemp(prefix='akit-redir-push-'))
        self.addCleanup(shutil.rmtree, repo, True)
        git = ['git', '-c', 'user.name=T', '-c', 'user.email=t@example.invalid', '-c', 'commit.gpgsign=false']
        subprocess.run(git + ['init', '-q', '-b', 'feature/x', repo], check=True, capture_output=True)
        subprocess.run(git + ['commit', '-q', '--allow-empty', '-m', 'init'], cwd=repo, check=True, capture_output=True)
        for written in ('git push --force-with-lease "$(2>/dev/null git checkout -q main)"',
                        'echo "$(2>/dev/null git switch main)" && git push -f'):
            with self.subTest(cmd=written):
                decision, out = bash(written, cwd=repo)
                self.assertEqual(decision, 'deny')
                self.assertIn('main', reason(out))
        self.assertEqual(bash('git push --force-with-lease "$(2>/dev/null git checkout -q feature/x)"', cwd=repo)[0], None)


if __name__ == '__main__':
    unittest.main()
