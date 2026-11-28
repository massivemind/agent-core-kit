"""The shell guard reads the targets of the writers that name a file or folder in their options or input: apply_patch
through the shell tool, patch(1), git apply, dd's of=, archive extraction (tar -C/-x, unzip -d, 7z -o, and the like),
compressors, scp's local destination and download-to-file options (curl -o/-O/--output-dir, wget -O/-P, the current
folder for a plain wget). A target in a protected folder is denied like a redirect's; a writer whose target the guard
cannot name is denied while protected folders are configured. Nothing here downloads, extracts or applies anything:
every command only goes through guard.py."""
import io
import os
import shutil
import sys
import tarfile
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import bash, make_local  # noqa: E402

B, E = '*** Begin Patch\n', '*** End Patch\n'
DIFF = ('diff --git a/{0}/p.txt b/{0}/p.txt\n--- a/{0}/p.txt\n+++ b/{0}/p.txt\n@@ -1 +1 @@\n-one\n+uno\n')
URL = 'https://example.invalid/x'

INTO_PROTECTED = [
    # dd's output operand, a new folder
    'dd if=/dev/zero of=lake-data/x bs=1 count=1', 'mkdir -p lake-data/new',
    # downloads
    'curl -o lake-data/x ' + URL, 'curl -sSLo lake-data/x ' + URL, 'curl --output lake-data/x ' + URL,
    'curl -O --output-dir lake-data ' + URL, 'cd lake-data && curl -O ' + URL, 'curl -D lake-data/h ' + URL,
    'wget -O lake-data/x ' + URL, 'wget -P lake-data ' + URL, 'wget --directory-prefix=lake-data ' + URL,
    'wget --dir=lake-data ' + URL, 'cd lake-data && wget ' + URL, 'scp host:x lake-data/', 'scp -P 22 host:x ./lake-data/y',
    # archive extraction, archives written, compressors
    'tar -xf plain/a.tar -C lake-data', 'tar xf plain/a.tar -C lake-data', 'tar xfC plain/a.tar lake-data',
    'tar --extract --file=plain/a.tar --directory=lake-data', 'tar -x --dir=lake-data -f plain/a.tar',
    'cd lake-data && tar -xf ../plain/a.tar', 'tar -C plain -C ../lake-data -xf plain/a.tar',
    'tar -czf lake-data/a.tgz plain', 'bsdtar -xf plain/a.tar -C lake-data',
    'unzip plain/a.zip -d lake-data', 'unzip -o plain/a.zip -dlake-data', 'cd lake-data && unzip ../plain/a.zip',
    'zip lake-data/a.zip plain/x', '7z x plain/a.7z -olake-data', 'gunzip lake-data/x.gz', 'gzip lake-data/x',
    'zstd -o lake-data/x.zst plain/x', 'cd lake-data && ar x ../plain/lib.a',
    # patch appliers
    'patch -p1 < plain/prot.diff', 'patch -p1 -i plain/prot.diff', 'patch -p1 --input=plain/prot.diff',
    'patch --reverse -p1 < plain/prot.diff', 'cat plain/prot.diff | patch -p1', 'patch -d lake-data -p0 < plain/rel.diff',
    'patch --dir=lake-data -p0 < plain/rel.diff', 'patch lake-data/p.txt plain/rel.diff',
    'git apply plain/prot.diff', 'git apply < plain/prot.diff', 'git apply -R plain/prot.diff',
    'git apply --index plain/prot.diff', 'git apply --directory=lake-data plain/rel.diff',
    'git apply --dir=lake-data plain/rel.diff', 'git -C plain apply ../plain/prot.diff',
    "apply_patch <<'EOF'\n" + B + '*** Add File: lake-data/n.txt\n+hi\n' + E + 'EOF',
    "cd lake-data && apply_patch <<'EOF'\n" + B + '*** Add File: n.txt\n+hi\n' + E + 'EOF',
    'apply_patch "' + B + '*** Delete File: lake-data/p.txt\n' + E + '"',
    "applypatch <<'EOF'\n" + B + '*** Update File: plain/a.txt\n*** Move to: lake-data/a.txt\n@@\n-a\n+b\n' + E + 'EOF',
    'bash -lc "apply_patch <<\'EOF\'\n' + B + '*** Delete File: lake-data/p.txt\n' + E + 'EOF"',
    'codex --codex-run-as-apply-patch "' + B + '*** Add File: lake-data/n.txt\n+hi\n' + E + '"',
]

ELSEWHERE = [
    'dd if=/dev/zero of=plain/x bs=1 count=1', 'dd if=lake-data/x of=plain/y', 'mkdir -p plain/new',
    'curl -o plain/x ' + URL, 'curl -s ' + URL, 'curl -fsSL ' + URL + ' | jq .', 'curl -O ' + URL,
    'curl -H "Accept: x" -X POST -d @plain/body.json ' + URL,
    'wget ' + URL, 'wget -O plain/x ' + URL, 'wget -O - ' + URL, 'wget -qO- ' + URL, 'wget --spider ' + URL,
    'scp host:x plain/', 'scp plain/x host:lake-data/',
    'tar -xf plain/a.tar -C plain', 'tar -xf plain/a.tar', 'tar -tf plain/a.tar', 'tar -czf plain/a.tgz lake-data',
    'tar -xOf plain/a.tar', 'unzip plain/a.zip -d plain', 'unzip -l plain/a.zip', 'unzip plain/a.zip',
    'zip -r plain/a.zip lake-data', '7z x plain/a.7z -oplain', 'gunzip -c lake-data/x.gz > plain/x', 'gzip plain/x',
    'ar x plain/lib.a',
    'patch -p1 < plain/free.diff', 'patch -d plain -p0 < plain/rel.diff', 'patch plain/p.txt plain/rel.diff',
    'patch --dry-run -p1 < plain/prot.diff', 'cat plain/free.diff | patch -p1',
    'git apply plain/free.diff', 'git apply --check plain/prot.diff', 'git apply --stat plain/prot.diff',
    'git apply --cached plain/prot.diff', 'git apply --directory=plain plain/rel.diff',
    "apply_patch <<'EOF'\n" + B + '*** Add File: plain/n.txt\n+hi\n' + E + 'EOF',
    'codex exec "hello"',
]

UNNAMED = [  # the guard cannot tell what these write
    'git diff | patch -p1', 'git diff | git apply', 'patch -p1 < "$PATCHFILE"', 'tar -xPf plain/a.tar -C plain',
    'cpio -idv < plain/a.cpio', 'unzip -: plain/a.zip -d plain', 'curl -K plain/cfg', 'apply_patch < plain/free.diff',
    'codex apply 123', 'tar -x --to-command=cat -f plain/a.tar',
]


class ShellWriters(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix='akit-writers-')
        self.addCleanup(shutil.rmtree, self.work, True)
        for folder in ('lake-data', 'plain', '.git'):
            os.makedirs(os.path.join(self.work, folder))
        for name, text in (('prot.diff', DIFF.format('lake-data')), ('free.diff', DIFF.format('plain')),
                           ('rel.diff', '--- p.txt\n+++ p.txt\n@@ -1 +1 @@\n-one\n+uno\n')):
            with open(os.path.join(self.work, 'plain', name), 'w') as fh:
                fh.write(text)
        with tarfile.open(os.path.join(self.work, 'plain', 'a.tar'), 'w') as tar:  # tar -x reads the member list
            info = tarfile.TarInfo('n.txt')
            info.size = 3
            tar.addfile(info, io.BytesIO(b'hi\n'))
        self.protected = make_local({'protected_dirs': ['lake-data']})
        self.open = make_local({'protected_dirs': []})
        for local in (self.protected, self.open):
            self.addCleanup(shutil.rmtree, local, True)

    def decide(self, command, local=None):
        decision, out = bash(command, cwd=self.work, local=local or self.protected)
        return decision, (out['hookSpecificOutput']['permissionDecisionReason'] if out else '')

    def test_a_writer_into_a_protected_folder_is_denied(self):
        for command in INTO_PROTECTED:
            with self.subTest(command=command):
                decision, why = self.decide(command)
                self.assertEqual(decision, 'deny')
                self.assertIn('protected folder', why)

    def test_the_same_writers_elsewhere_pass(self):
        for command in ELSEWHERE:
            with self.subTest(command=command):
                self.assertEqual(self.decide(command), (None, ''))

    def test_a_writer_whose_target_cannot_be_named_is_denied(self):
        for command in UNNAMED:
            with self.subTest(command=command):
                decision, why = self.decide(command)
                self.assertEqual(decision, 'deny')
                self.assertIn('cannot', why)

    def test_without_protected_folders_nothing_changes(self):
        for command in INTO_PROTECTED + ELSEWHERE + UNNAMED:
            with self.subTest(command=command):
                self.assertEqual(self.decide(command, self.open)[0], None)

    def test_a_shell_apply_patch_path_is_read_as_codex_opens_it(self):
        home = make_local({'protected_dirs': ['~/vault-data']})
        self.addCleanup(shutil.rmtree, home, True)
        literal = make_local({'protected_dirs': [os.path.join(self.work, '~', 'kept')]})
        self.addCleanup(shutil.rmtree, literal, True)
        tilde = "apply_patch <<'EOF'\n" + B + '*** Add File: ~/%s/n.txt\n+hi\n' + E + 'EOF'
        self.assertEqual(self.decide(tilde % 'vault-data', home)[0], 'deny')  # read as the home folder
        self.assertEqual(self.decide(tilde % 'kept', literal)[0], 'deny')  # and as the folder ./~ Codex opens
        moved = "apply_patch <<'EOF'\n" + B + '*** Update File: lake-data/a.txt\n*** Move to: plain/a.txt\n@@\n-a\n+b\n' + E
        self.assertEqual(self.decide(moved + 'EOF')[0], 'deny')  # a move removes its source
        lowered = "apply_patch <<'EOF'\n" + B + '*** add file: lake-data/n.txt\n+hi\n' + E + 'EOF'
        self.assertEqual(self.decide(lowered)[0], 'deny')  # a header-like line counts, whatever Codex makes of it


if __name__ == '__main__':
    unittest.main()
