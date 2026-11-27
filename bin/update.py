#!/usr/bin/env python3
"""Verified kit updates and their rollback. install.sh --update and --rollback run this.

  update.py update <tag|commit> [--confirm <commit>]
      Fetch origin, resolve the ref and refuse a branch (a moving ref). Show the commits and the full diff of every
      file the installer manages, then change nothing until the exact commit is confirmed: --confirm <full commit id>,
      or typed at the prompt when stdin is a terminal. Then record the version snapshot (the commit installed now and
      the new one) in local/versions.json, check out the new commit (detached) and run its own install.sh --sync. If
      that sync fails (it rolls itself back), the previous commit is checked out again.
  update.py rollback
      Check out the commit recorded before the last update and run its install.sh --sync. The sync's backup in
      local/backups/ also holds every installed file the update replaced.

The kit folder must be a git checkout with no changes to tracked files; local/ and build/ are ignored by git.
"""
import json
import os
import re
import subprocess
import sys
import time

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('AGENT_CORE_DIR', CORE)
sys.path.insert(0, os.path.join(CORE, 'claude', 'hooks'))
import common  # noqa: E402

# What install.sh builds and installs from: a change here changes what runs with your authority.
MANAGED = ('install.sh', 'bin', 'claude', 'adapters', 'skills', 'templates', 'config.example.json', 'vendor', 'tools')
VERSIONS = os.path.join(common.LOCAL, 'versions.json')
FULL_SHA = re.compile(r'^[0-9a-f]{40}$')


def git(*args, check=True):
    out = subprocess.run(['git', '-C', CORE] + list(args), capture_output=True, text=True)
    if check and out.returncode:
        raise RuntimeError('git %s failed: %s' % (' '.join(args), (out.stderr or out.stdout).strip()[:500]))
    return out


def head():
    return git('rev-parse', 'HEAD').stdout.strip()


def resolve(ref):
    """(commit, kind) for a tag or a full commit id; a branch, or anything else that can move, is refused."""
    if not ref or ref.startswith('-'):
        raise RuntimeError('name a release tag or a full 40-character commit id')
    is_tag = git('show-ref', '--verify', '--quiet', 'refs/tags/' + ref, check=False).returncode == 0
    is_branch = any(git('show-ref', '--verify', '--quiet', prefix + ref, check=False).returncode == 0
                    for prefix in ('refs/heads/', 'refs/remotes/origin/'))
    if is_branch and not is_tag:
        raise RuntimeError('%s is a branch, which moves; an update runs only a release tag or a full commit id you '
                           'have checked' % ref)
    if not is_tag and not FULL_SHA.match(ref):
        raise RuntimeError('%s is neither a release tag nor a full 40-character commit id' % ref)
    commit = git('rev-parse', '--verify', '--quiet', ref + '^{commit}', check=False).stdout.strip()
    if not commit:
        raise RuntimeError('%s is not a commit in this checkout (after fetching origin)' % ref)
    return commit, 'tag' if is_tag else 'commit'


def signature(ref, kind):
    if kind != 'tag':
        return 'a pinned commit id (no signature to check)'
    out = git('verify-tag', ref, check=False)
    if out.returncode == 0:
        return 'tag %s has a good signature' % ref
    return 'tag %s is not signed, or its signature cannot be checked here' % ref


def read_versions():
    try:
        with open(VERSIONS, encoding='utf-8') as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def write_versions(rows):
    os.makedirs(common.LOCAL, exist_ok=True)
    tmp = VERSIONS + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(rows, fh, indent=1)
        fh.write('\n')
    os.replace(tmp, VERSIONS)


def switch(commit):
    git('checkout', '-q', '--detach', commit)


def sync():
    """The checked-out version's own installer. Its backup is named <stamp>-update and holds every installed file the
    sync replaces, the kit's own unchanged copies included: the version snapshot --restore can put back."""
    env = dict(os.environ, AGENT_CORE_BACKUP_SUFFIX='-update', AGENT_CORE_VERSION_SNAPSHOT='1')
    env.pop('AGENT_CORE_BACKUP', None)
    return subprocess.run(['bash', os.path.join(CORE, 'install.sh'), '--sync'], env=env).returncode


def clean_tree():
    return not git('status', '--porcelain', '--untracked-files=no').stdout.strip()


def confirmed(commit, given):
    if given:
        return given == commit
    if not sys.stdin.isatty():
        return False
    try:
        typed = input('Type the first 12 characters of %s to install it: ' % commit).strip()
    except EOFError:
        return False
    return len(typed) >= 12 and commit.startswith(typed)


def update(ref, given=None):
    if not clean_tree():
        print('update: the kit checkout has changes to tracked files; commit or stash them first. Nothing changed.')
        return 1
    if git('remote', check=False).stdout.split():
        git('fetch', '--quiet', '--tags', 'origin')
    try:
        commit, kind = resolve(ref)
    except RuntimeError as exc:
        print('update: %s. Nothing changed.' % exc)
        return 1
    current = head()
    if commit == current:
        print('update: %s is already checked out; run bash %s --sync to reinstall it.' % (commit, common.tilde(
            os.path.join(CORE, 'install.sh'))))
        return 0
    print('update: %s -> %s (%s; %s)' % (current, commit, ref, signature(ref, kind)))
    log = git('log', '--oneline', '%s..%s' % (current, commit), check=False).stdout
    print('commits: %d new\n%s' % (len(log.splitlines()), log))
    print(git('diff', '--stat', current, commit, '--', *MANAGED).stdout)
    print(git('diff', current, commit, '--', *MANAGED).stdout)
    if not confirmed(commit, given):
        print('update: not confirmed, so nothing changed. Read the diff above, then rerun with: '
              'bash %s --update %s --confirm %s' % (common.tilde(os.path.join(CORE, 'install.sh')), ref, commit))
        return 2
    rows = read_versions()
    rows.append({'from': current, 'to': commit, 'ref': ref, 'at': time.strftime('%Y-%m-%dT%H:%M:%S')})
    write_versions(rows)
    switch(commit)
    rc = sync()
    if rc:
        switch(current)
        rows.pop()
        write_versions(rows)
        print('update: the sync of %s failed and rolled itself back; the kit is at %s again.' % (commit, current))
        return rc
    print('update: installed %s. Go back with: bash %s --rollback' % (commit, common.tilde(
        os.path.join(CORE, 'install.sh'))))
    return 0


def rollback():
    rows = read_versions()
    if not rows:
        print('rollback: %s records no update to go back from.' % common.tilde(VERSIONS))
        return 1
    if not clean_tree():
        print('rollback: the kit checkout has changes to tracked files; commit or stash them first. Nothing changed.')
        return 1
    last = rows[-1]
    current = head()
    if current != last['to']:
        print('rollback: the kit is at %s, not at %s that the last update installed. Nothing changed.'
              % (current, last['to']))
        return 1
    print('rollback: %s -> %s (the version installed before %s)' % (current, last['from'], last['at']))
    switch(last['from'])
    rc = sync()
    if rc:
        switch(current)
        print('rollback: the sync of %s failed and rolled itself back; the kit is at %s again.' % (last['from'], current))
        return rc
    rows.append({'from': current, 'to': last['from'], 'ref': 'rollback', 'at': time.strftime('%Y-%m-%dT%H:%M:%S')})
    write_versions(rows)
    return 0


def main(argv):
    if len(argv) >= 2 and argv[0] == 'update':
        given = argv[argv.index('--confirm') + 1] if '--confirm' in argv[2:-1] else None
        return update(argv[1], given)
    if argv[:1] == ['rollback']:
        return rollback()
    print(__doc__)
    return 2


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except RuntimeError as exc:
        print('update: %s' % exc)
        sys.exit(1)
