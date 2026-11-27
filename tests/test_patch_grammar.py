"""codex_hook.py reads an apply_patch body the way Codex does, and denies what it cannot read.

The forms below were measured offline with codex-cli 0.154.0's own apply-patch mode in a scratch folder (each variant
in a fresh folder; which files it wrote, removed or changed): Codex trims a hunk header line of leading and trailing
whitespace (Unicode spaces such as no-break space included) before it matches the exact, case-sensitive marker, keeps
the rest of the line as the path (a leading space included), and wants Move to: at the start of its line. A patch
that the guard cannot read, or that names no file, is denied; every header-like line's path is checked against
protected_dirs as well, so a form read differently by the two parsers can only cost a deny.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import CORE, HOOKS, LOCAL, env_for, make_local  # noqa: E402

os.environ['AGENT_CORE_DIR'] = CORE  # the in-process import sees the same kit and local/ as the other suites
os.environ['AGENT_CORE_LOCAL'] = LOCAL
sys.path.insert(0, HOOKS)
import codex_hook  # noqa: E402

B, E = '*** Begin Patch\n', '*** End Patch\n'
NBSP, EMSP = ' ', ' '


def paths(body):
    return [(op, path, source) for op, path, hunks, source in codex_hook.patch_files(body)]


class CodexGrammar(unittest.TestCase):
    """What Codex accepted (rc 0, the file written) and refused, as the parser must read it."""

    def test_header_whitespace_is_trimmed_as_codex_trims_it(self):
        for lead in ('  ', '\t', NBSP, EMSP, '\x0b'):
            self.assertEqual(paths(B + lead + '*** Add File: d/a.txt\n+hi\n' + E), [('Add', 'd/a.txt', None)], repr(lead))
        self.assertEqual(paths(B + '*** Add File: d/a.txt   \n+hi\n' + E), [('Add', 'd/a.txt', None)])
        self.assertEqual(paths(B + '  *** Delete File: d/gone.txt\n' + E), [('Delete', 'd/gone.txt', None)])
        self.assertEqual(paths(B + '  *** Update File: u.txt\n@@\n-one\n+uno\n' + E), [('Update', 'u.txt', None)])
        crlf = (B + '*** Add File: d/a.txt\n+hi\n' + E).replace('\n', '\r\n')
        self.assertEqual(paths(crlf), [('Add', 'd/a.txt', None)])

    def test_the_path_is_the_rest_of_the_line_with_a_leading_space_kept(self):
        self.assertEqual(paths(B + '*** Add File:  d/a.txt\n+hi\n' + E), [('Add', ' d/a.txt', None)])

    def test_move_to_starts_its_line_and_loses_trailing_whitespace(self):
        body = B + '*** Update File: u.txt\n*** Move to: d/m.txt\t\n@@\n-one\n+uno\n' + E
        self.assertEqual(paths(body), [('Update', 'd/m.txt', 'u.txt')])
        # indented, it is a context line of the update (Codex: "Failed to find expected lines"), not a move
        body = B + '*** Update File: u.txt\n  *** Move to: d/m.txt\n@@\n-one\n+uno\n' + E
        self.assertEqual(paths(body), [('Update', 'u.txt', None)])

    def test_markers_heredoc_and_hunk_boundaries(self):
        add = '*** Add File: d/a.txt\n+hi\n'
        for body in ('\n\n' + B + add + E, '  *** Begin Patch\n' + add + '  *** End Patch\n',
                     "<<'EOF'\n" + B + add + E + 'EOF\n', '<<EOF\n' + B + add + E + 'EOF\n'):
            self.assertEqual(paths(body), [('Add', 'd/a.txt', None)], repr(body[:20]))
        two = B + '*** Add File: d/a.txt\n+hi\n  *** Add File: d/b.txt\n+yo\n' + E
        self.assertEqual(paths(two), [('Add', 'd/a.txt', None), ('Add', 'd/b.txt', None)])
        upd = B + '*** Update File: u.txt\n@@\n-one\n+uno\n\n*** Add File: d/a.txt\n+hi\n' + E
        self.assertEqual(paths(upd), [('Update', 'u.txt', None), ('Add', 'd/a.txt', None)])

    def test_forms_codex_refuses_raise(self):
        for body in (B + '*** add file: d/a.txt\n+hi\n' + E, B + '*** Add File:d/a.txt\n+hi\n' + E,
                     B + '***  Add File: d/a.txt\n+hi\n' + E, B + '\x1f*** Add File: d/a.txt\n+hi\n' + E,
                     '*** Add File: d/a.txt\n+hi\n' + E, B + '*** Add File: d/a.txt\n+hi\n',
                     B + 'garbage\n' + E, B + '\n*** Add File: d/a.txt\n+hi\n' + E,
                     B + '*** Update File: u.txt\n*** Move to: d/m.txt\n' + E):
            with self.assertRaises(codex_hook.PatchError, msg=repr(body)):
                codex_hook.patch_files(body)
        self.assertEqual(codex_hook.patch_files(B + E), [])


class PrePatch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='akit-grammar-')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        os.makedirs(os.path.join(self.tmp, 'lake-data'))
        os.makedirs(os.path.join(self.tmp, 'plain'))
        self.local = make_local({'protected_dirs': ['lake-data']})
        self.addCleanup(shutil.rmtree, self.local, True)

    def decide(self, body, tool_input=None):
        payload = {'hook_event_name': 'PreToolUse', 'tool_name': 'apply_patch', 'cwd': self.tmp,
                   'tool_input': tool_input if tool_input is not None else {'command': body}}
        out = subprocess.run([sys.executable, os.path.join(HOOKS, 'codex_hook.py'), 'pre-patch'],
                             input=json.dumps(payload), capture_output=True, text=True, env=env_for(self.local),
                             timeout=30)
        return json.loads(out.stdout)['hookSpecificOutput']['permissionDecision'] if out.stdout.strip() else None

    def test_an_indented_header_into_a_protected_dir_is_denied(self):
        for lead in ('  ', '\t', NBSP):
            self.assertEqual(self.decide(B + lead + '*** Add File: lake-data/n.txt\n+hi\n' + E), 'deny', repr(lead))
        self.assertEqual(self.decide(B + '*** Add File: plain/a.txt\n+hi\n  *** Add File: lake-data/b.txt\n+x\n' + E),
                         'deny')

    def test_a_path_with_a_leading_space_is_checked_as_codex_opens_it(self):
        os.symlink(os.path.join(self.tmp, 'lake-data'), os.path.join(self.tmp, ' alias'))
        self.assertEqual(self.decide(B + '*** Add File:  alias/n.txt\n+hi\n' + E), 'deny')

    def test_a_tilde_path_is_checked_as_the_folder_codex_opens(self):
        os.symlink(os.path.join(self.tmp, 'lake-data'), os.path.join(self.tmp, '~'))
        self.assertEqual(self.decide(B + '*** Add File: ~/n.txt\n+hi\n' + E), 'deny')

    def test_a_patch_that_names_no_file_is_denied(self):
        self.assertEqual(self.decide(B + 'garbage\n' + E), 'deny')
        self.assertEqual(self.decide(B + E), 'deny')
        self.assertEqual(self.decide('*** Add File: plain/n.txt\n+hi\n'), 'deny', 'no Begin/End markers')
        self.assertEqual(self.decide('', {'patch': B + '*** Add File: plain/n.txt\n+hi\n' + E}), 'deny',
                         'the patch is not in tool_input.command')

    def test_a_header_like_line_naming_a_protected_dir_is_denied_wherever_it_is(self):
        self.assertEqual(self.decide(B + '*** add file: lake-data/n.txt\n+hi\n' + E), 'deny')
        with open(os.path.join(self.tmp, 'plain', 'u.txt'), 'w') as fh:
            fh.write('one\n')
        self.assertEqual(self.decide(B + '*** Update File: plain/u.txt\n@@\n-one\n+two\n *** Add File: lake-data/x\n' + E),
                         'deny')

    def test_ordinary_patches_still_pass(self):
        with open(os.path.join(self.tmp, 'plain', 'u.txt'), 'w') as fh:
            fh.write('one\n')
        self.assertIsNone(self.decide(B + '  *** Add File: plain/n.txt\n+hi\n' + E))
        self.assertIsNone(self.decide(B + '*** Update File: plain/u.txt\n@@\n-one\n+two\n' + E))
        self.assertIsNone(self.decide("<<'EOF'\n" + B + '*** Add File: plain/m.txt\n+hi\n' + E + 'EOF\n'))
        self.assertIsNone(self.decide(''), 'an empty patch writes nothing')


if __name__ == '__main__':
    unittest.main()
