#!/usr/bin/env python3
"""agent-core hooks for Codex: one thin adapter in front of the same scripts Claude Code runs.

  codex_hook.py pre-bash        PreToolUse Bash -> guard.py (deny with the alternative; a lone rm -r becomes trash.py),
                                as tool codex for the .agent-lane check
  codex_hook.py pre-patch       PreToolUse apply_patch, read with Codex's own grammar: every path it adds, updates,
                                deletes or moves (source and destination), and every path a header-like line names,
                                against config protected_dirs, then budget.py's check for each file it writes, in this
                                one process (no subprocess per file). A patch it cannot read, or one naming no file,
                                is denied
  codex_hook.py stop            Stop -> stop_steps.py, with Codex update_plan calls read as the task list; does nothing
                                when config stop_hook is false
  codex_hook.py session-start   SessionStart -> session_start.py (plain stdout becomes developer context)
  codex_hook.py prompt          UserPromptSubmit -> capture.py, signals tagged tool=codex; only turns the user typed
                                (not exec, subagent or guardian sessions, heartbeats or delegations), as learn.py mine

Codex sends the same JSON shape as Claude Code for these events (checked on codex-cli 0.163): the shell tool is
tool_name "Bash" with tool_input.command a string; edits are tool_name "apply_patch" with the raw patch in
tool_input.command. Decisions go back in Claude's format, which Codex reads. Prints nothing to allow.

pre-bash and pre-patch are guards and fail closed: input that is not JSON, a guard script that crashes or prints
nothing after failing, a timeout, or the adapter's own error prints a deny. stop, session-start and prompt are
advisory and fail open: their errors print nothing. Every error goes to learning/hook-errors.log.
"""
import json
import os
import re
import subprocess
import sys
import time

STARTED = None  # set by main(): when this hook process began, which Codex's hook timeout counts from

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common  # noqa: E402

# Codex's apply_patch grammar, measured offline on codex-cli 0.154.0 (tests/test_patch_grammar.py lists each form):
# the patch is trimmed and split on \n (a \r before it dropped); its first and last lines, trimmed, are the Begin and
# End markers (a <<EOF, <<'EOF' or <<"EOF" heredoc around them is accepted). A hunk header is a line that, with
# leading and trailing whitespace trimmed (Rust's char::is_whitespace, so no-break and other Unicode spaces too),
# starts with one of the exact, case-sensitive markers below; the path is the rest of that line as it stands, a
# leading space included. Move to: must start its line, right after the Update File header. An Add File hunk takes
# the +lines that follow; an Update File hunk takes @@ chunks until a line that starts with ***.
BEGIN_PATCH, END_PATCH = '*** Begin Patch', '*** End Patch'
ADD_FILE, DELETE_FILE, UPDATE_FILE, MOVE_TO = '*** Add File: ', '*** Delete File: ', '*** Update File: ', '*** Move to: '
END_OF_FILE = '*** End of File'
HEREDOC_OPENERS = ('<<EOF', "<<'EOF'", '<<"EOF"')
RUST_WS = ('\t\n\x0b\x0c\r \x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a'
           '\u2028\u2029\u202f\u205f\u3000')
# Any line that could be meant as a header, in any case and spacing: its paths are checked against protected_dirs too,
# so a form this parser and Codex read differently can only cost a deny, never let a protected write through.
HEADER_LIKE = re.compile(r'^\*+\s*(?:(?:add|update|delete)\s*file|move\s*to)\s*:(.*)$', re.I | re.S)


GUARDED = ('pre-bash', 'pre-patch')  # fail closed; every other mode is advisory and fails open


class GuardFailed(Exception):
    pass


def time_left(mode, since=None):
    """Seconds this adapter may still spend: Codex's hook timeout for mode, less the margin it keeps to print a deny,
    counted from since (else from the hook process's start, else from now: a caller that imports this module)."""
    limit = common.CODEX_HOOK_TIMEOUTS.get(mode, 10) - common.CODEX_ADAPTER_MARGIN
    start = since if since is not None else STARTED if STARTED is not None else time.monotonic()
    return limit - (time.monotonic() - start)


def run(script, payload, extra_env=None, guard=False, mode=''):
    """The script's decision (stdout). guard=True: a script that exits non-zero without a decision raises GuardFailed,
    so the caller denies instead of reading the silence as an allow. The script is stopped before Codex's own hook
    timeout for mode would kill the adapter (subprocess.TimeoutExpired: a guard mode denies)."""
    out = subprocess.run([sys.executable, os.path.join(HERE, script)], input=json.dumps(payload), capture_output=True,
                         text=True, timeout=max(0.5, time_left(mode)), env=dict(os.environ, **(extra_env or {})))
    if guard and out.returncode != 0 and not out.stdout.strip():
        raise GuardFailed('%s exited %d without a decision: %s' % (script, out.returncode, out.stderr.strip()[-300:]))
    return out.stdout.strip()


class PatchError(ValueError):
    """The patch is not in a form Codex's apply_patch accepts."""


class PatchTooBig(Exception):
    """The patch cannot be read and checked before Codex's hook timeout."""


TOO_BIG = 'This patch is too big to check within the hook time limit, so it is denied. Split it into smaller patches.'


def clock(since, every=256):
    """A tick() for the loops of one pre-patch check: it raises PatchTooBig once the time time_left allows from since
    is spent, reading the clock every `every` ticks, so no loop over a huge patch runs past Codex's hook timeout."""
    count = [0]

    def tick():
        count[0] += 1
        if count[0] % every == 0 and time_left('pre-patch', since) <= 0:
            raise PatchTooBig()
    return tick


def _no_tick():
    pass


def _trim(text):
    return text.strip(RUST_WS)


def patch_body(patch):
    """The lines between the Begin and End markers, as Codex splits them; PatchError when the markers are missing."""
    lines = [line[:-1] if line.endswith('\r') else line for line in _trim(patch).split('\n')]
    if len(lines) >= 4 and lines[0] in HEREDOC_OPENERS and _trim(lines[-1]).endswith('EOF'):
        lines = lines[1:-1]
    if len(lines) < 2 or _trim(lines[0]) != BEGIN_PATCH or _trim(lines[-1]) != END_PATCH:
        raise PatchError('the patch does not start with %r and end with %r' % (BEGIN_PATCH, END_PATCH))
    return lines[1:-1]


def _update_chunk(lines, first):
    """(chunk, lines used) for one @@ chunk of an Update File hunk; a chunk is a list of (' '|'-'|'+', text)."""
    head = _trim(lines[0])
    if head == '@@' or lines[0].startswith('@@ '):
        start = 1
    elif first:
        start = 0  # the first chunk may leave out its @@ line
    else:
        raise PatchError('an update chunk must start with @@, not %r' % lines[0][:80])
    chunk, used = [], 0
    for line in lines[start:]:
        if _trim(line) == END_OF_FILE:
            if not used:
                break
            used += 1
            break
        if line == '':
            chunk.append((' ', ''))
        elif line[0] in ' +-':
            chunk.append((line[0], line[1:]))
        else:
            break
        used += 1
    if not used:
        raise PatchError('an update chunk holds no lines')
    return chunk, start + used


def patch_files(patch, tick=_no_tick):
    """[(op, path, hunks, source)] from an apply_patch body, read the way Codex reads it (see the grammar above);
    PatchError when Codex would refuse the patch. hunks are lists of (' '|'-'|'+', text); source is the path a Move to:
    leaves (the file is removed there), else None. Paths are exactly what Codex opens, leading spaces included."""
    lines, files, i = patch_body(patch), [], 0
    while i < len(lines):
        tick()
        head = _trim(lines[i])
        i += 1
        if head.startswith(ADD_FILE):
            added = []
            while i < len(lines) and lines[i].startswith('+'):
                tick()
                added.append(('+', lines[i][1:]))
                i += 1
            files.append(('Add', head[len(ADD_FILE):], [added], None))
        elif head.startswith(DELETE_FILE):
            files.append(('Delete', head[len(DELETE_FILE):], [], None))
        elif head.startswith(UPDATE_FILE):
            path, source = head[len(UPDATE_FILE):], None
            if i < len(lines) and lines[i].startswith(MOVE_TO):
                path, source = lines[i][len(MOVE_TO):].rstrip(RUST_WS), path
                i += 1
            chunks = []
            while i < len(lines):
                tick()
                if not _trim(lines[i]):
                    i += 1
                    continue
                if lines[i].startswith('***'):
                    break
                chunk, used = _update_chunk(lines[i:], not chunks)
                chunks.append(chunk)
                i += used
            if not chunks:
                raise PatchError('the update of %r holds no change' % path[:80])
            files.append(('Update', path, chunks, source))
        else:
            raise PatchError('%r is not a hunk header' % head[:80])
    return [(op, path, [h for h in hunks if h], source) for op, path, hunks, source in files]


def header_like_paths(text, tick=_no_tick):
    """Every path a header-like line names, in each spelling a reader might take from it (as written, without the
    marker's one space, trimmed): checked against protected_dirs over and above what patch_files parses."""
    out = set()
    for line in str(text).split('\n'):
        tick()
        m = HEADER_LIKE.match(line.strip())
        if not m:
            continue
        rest = m.group(1)
        for p in (rest, rest[1:] if rest.startswith(' ') else rest, rest.strip(), _trim(rest), rest.rstrip(RUST_WS)):
            if p:
                out.add(p)
    return out


def _strings(value, depth=0):
    if depth > 8:
        return
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item, depth + 1)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item, depth + 1)


def apply_hunks(old, hunks, tick=_no_tick):
    """The file after the patch. A hunk whose context is not found adds its new lines at the end, which still
    counts lines and finds added log entries correctly. The context search ticks the clock at every position, so many
    unmatched hunks in a big file stop at the deadline (PatchTooBig) instead of running past Codex's hook timeout."""
    lines, pos = old.split('\n'), 0
    for hunk in hunks:
        tick()
        before = [t for k, t in hunk if k in ' -']
        after = [t for k, t in hunk if k in ' +']
        at = None
        for i in range(pos, len(lines) - len(before) + 1) if before else ():
            tick()
            if lines[i:i + len(before)] == before:
                at = i
                break
        if at is None or not before:
            lines += [t for k, t in hunk if k == '+']
            continue
        lines[at:at + len(before)] = after
        pos = at + len(after)
    return '\n'.join(lines)


def deny(reason):
    return common.deny_json(reason)


def _protected(path, cwd):
    """Codex opens a patch path literally (a leading ~ is a folder name); the home-folder reading is checked too."""
    return common.protected_hit(path, cwd, literal=True) or common.protected_hit(path, cwd)


UNREADABLE_PATCH = ('This patch is not in a form the guard can read (%s), so which files it writes cannot be checked; '
                    'it is denied. Codex applies only *** Begin Patch / *** Add File: <path> ... *** End Patch.')


def pre_patch(data):
    try:
        import budget  # in-process: a patch of many files costs one hook process, not one per file
    except BaseException as exc:  # a broken or missing budget.py must not let the patch through
        raise GuardFailed('budget.py could not be loaded: %r' % (exc,))
    since = STARTED if STARTED is not None else time.monotonic()
    try:  # every loop below ticks the clock: a patch too big to check in time is denied before Codex kills the hook
        return _pre_patch(data, budget, since, clock(since))
    except PatchTooBig:
        return deny(TOO_BIG)


def _pre_patch(data, budget, since, tick):
    tool_input = data.get('tool_input') or {}
    if not isinstance(tool_input, dict):
        return deny(UNREADABLE_PATCH % 'tool_input is not an object')
    patch = tool_input.get('command') if isinstance(tool_input.get('command'), str) else ''
    cwd = data.get('cwd') or os.getcwd()
    broken = common.config_error()  # a config.json that cannot be used: no patch but its repair, whatever it names
    if broken:
        try:
            named = [p for op, path, hunks, source in patch_files(patch, tick) for p in (path, source) if p]
        except PatchError:
            named = []
        if not named or not all(common.is_config_file(p, cwd) for p in named):
            return deny(broken)
    texts = list(_strings(tool_input))
    suspects = set().union(*(header_like_paths(t, tick) for t in texts)) if texts else set()
    for p in suspects:  # every spelling of every header-like line
        tick()
        if _protected(p, cwd):
            return deny(common.PROTECTED_MSG % common.user())
    if not patch.strip(RUST_WS):
        if any(t.strip() for t in texts):
            return deny(UNREADABLE_PATCH % 'no patch text in tool_input.command')
        return ''
    try:
        files = patch_files(patch, tick)
    except PatchError as exc:
        return deny(UNREADABLE_PATCH % exc)
    if not files:
        return deny(UNREADABLE_PATCH % 'it names no file')
    for op, path, hunks, source in files:  # every path the patch writes, deletes or moves away from
        tick()
        if any(p and _protected(p, cwd) for p in (path, source)):
            return deny(common.PROTECTED_MSG % common.user())
        links = common.linked_elsewhere(path, cwd) if op != 'Delete' else 0  # Add and Update write the file in place
        if links:
            return deny(common.HARDLINK_MSG % links)
    for op, path, hunks, source in files:
        if time_left('pre-patch', since) <= 0:  # each file's budget check can be slow: read the clock every time
            raise PatchTooBig()
        if op == 'Delete':
            continue
        full = os.path.join(cwd, os.path.expanduser(path))
        if op == 'Add':
            new = '\n'.join(t for k, t in (hunks[0] if hunks else []) if k == '+') + '\n'
        else:
            try:
                new = apply_hunks(common.read(os.path.join(cwd, os.path.expanduser(source or path))), hunks, tick)
            except OSError:
                new = '\n'.join(t for h in hunks for k, t in h if k == '+')
        out = budget.check({'tool_name': 'Write', 'tool_input': {'file_path': full, 'content': new}, 'cwd': cwd})
        if out:
            return out
    return ''


def plan_events(path):
    """Codex update_plan calls as Claude TodoWrite events, so stop_steps sees open tasks the same way."""
    events = []
    try:
        with open(os.path.expanduser(path), encoding='utf-8', errors='replace') as fh:
            for line in fh:
                if 'update_plan' not in line:
                    continue
                try:
                    p = json.loads(line).get('payload') or {}
                    args = p.get('arguments') if 'arguments' in p else p.get('input')
                    args = json.loads(args) if isinstance(args, str) else args
                except ValueError:
                    continue
                if p.get('name') != 'update_plan' or not isinstance(args, dict):
                    continue
                todos = [{'content': i.get('step') or '', 'status': i.get('status') or 'pending'}
                         for i in args.get('plan') or [] if isinstance(i, dict)]
                events.append({'type': 'assistant', 'message': {'role': 'assistant', 'content': [
                    {'type': 'tool_use', 'name': 'TodoWrite', 'input': {'todos': todos}}]}})
    except OSError:
        pass
    return events


def stop(data):
    import stop_steps
    if data.get('stop_hook_active') or not common.config().get('stop_hook', True):
        return ''
    events = plan_events(data['transcript_path']) if data.get('transcript_path') else []
    hit = stop_steps.decide(data.get('last_assistant_message') or '', events)
    if not hit:
        return ''
    return json.dumps({'decision': 'block', 'reason': stop_steps.reason(*hit)})


def prompt(data):
    meta = common.codex_meta(data['transcript_path']) if data.get('transcript_path') else None
    if meta and not common.codex_typed(meta):
        return ''
    text = common.codex_user_text(str(data.get('prompt') or ''))
    if not text:
        return ''
    return run('capture.py', dict(data, prompt=text), {'AGENT_CORE_TOOL': 'codex'}, mode='prompt')


def main():
    global STARTED
    STARTED = time.monotonic()
    mode = sys.argv[1] if len(sys.argv) > 1 else ''
    limit = common.MAX_GUARD_INPUT if mode == 'pre-bash' else common.MAX_HOOK_INPUT
    try:
        data = common.read_hook_input(limit)  # bounded before parsing
    except common.InputTooLarge:
        if mode in GUARDED:
            print(deny(common.TOO_LARGE_INPUT % (limit // 2 ** 20)))
        return
    except Exception:
        if mode in GUARDED:
            print(deny(common.MALFORMED_INPUT))
        return
    try:
        if mode == 'pre-bash':
            out = run('guard.py', data, {'AGENT_CORE_TOOL': 'codex'}, guard=True, mode=mode) \
                if data.get('tool_name') == 'Bash' else ''
        elif mode == 'pre-patch':
            out = pre_patch(data) if data.get('tool_name') == 'apply_patch' else ''
        elif mode == 'stop':
            out = stop(data)
        elif mode == 'session-start':
            out = run('session_start.py', data, mode=mode)
        elif mode == 'prompt':
            out = prompt(data)
        else:
            out = ''
        if out:
            print(out)
    except Exception as exc:
        common.log_error('codex_hook ' + mode, exc)
        if mode in GUARDED:
            print(deny('The guard could not check this call, so it is denied. See the hook error log (%s). To get going '
                       'again, fix the Python the hook runs, or remove the kit\'s hooks with: bash install.sh --uninstall '
                       'in the agent-core-kit folder.' % common.tilde(common.ERRLOG)))


if __name__ == '__main__':
    main()
