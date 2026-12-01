"""Shared logic for agent-core-kit hooks and scripts (standard library only, Python 3.9+).

Paths: CORE is the kit (shared code), LOCAL holds everything personal (rulebook, config, learning loop data).
"""
import base64
import binascii
import hashlib
import json
import math
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import time
from collections import Counter

HOME = os.path.expanduser('~')
_HERE = os.path.dirname(os.path.abspath(__file__))


def _find_core():
    env = os.environ.get('AGENT_CORE_DIR')
    if env:
        return os.path.abspath(os.path.expanduser(env))
    try:
        with open(os.path.join(_HERE, '.core-dir'), encoding='utf-8') as fh:
            got = fh.read().strip()
        if got:
            return os.path.abspath(os.path.expanduser(got))
    except OSError:
        pass
    repo = os.path.dirname(os.path.dirname(_HERE))  # claude/hooks/common.py inside a kit checkout
    if os.path.isfile(os.path.join(repo, 'install.sh')) and os.path.isdir(os.path.join(repo, 'adapters')):
        return repo
    return os.path.join(HOME, 'agent-core-kit')


def _find_local():
    env = os.environ.get('AGENT_CORE_LOCAL')
    if env:
        return os.path.abspath(os.path.expanduser(env))
    try:
        with open(os.path.join(_HERE, '.local-dir'), encoding='utf-8') as fh:  # written by the installer
            got = fh.read().strip()
        if got:
            return os.path.abspath(os.path.expanduser(got))
    except OSError:
        pass
    return os.path.join(CORE, 'local')


CORE = _find_core()
LOCAL = _find_local()
LEARN = os.path.join(LOCAL, 'learning')
INBOX = os.path.join(LEARN, 'inbox')
STATE_FILE = os.path.join(LEARN, '.state.json')
ERRLOG = os.path.join(LEARN, 'hook-errors.log')
CONFIG_PATH = os.path.join(LOCAL, 'config.json')
RULEBOOK = os.path.join(LOCAL, 'AGENTS.md')
GENERATED = (os.path.join(HOME, '.claude', 'CLAUDE.md'), os.path.join(HOME, '.codex', 'AGENTS.md'))
ICLOUD_ROOTS = tuple(os.path.join(HOME, d) for d in ('Documents', 'Desktop', os.path.join('Library', 'Mobile Documents')))
BUDGETS = {'core': 120, 'adapter': 60, 'agents': 150, 'claude_adapter': 40, 'claude_full': 150, 'rule': 80}
DEFAULTS = {
    'user_name': '',
    'projects_root': '',
    'protected_dirs': [],
    'protected_supabase': {},
    'gated_models': ['fable'],
    'stop_hook': True,
    'icloud_warning': True,
    'spend_limit_usd': 5,
    'permission_mode': '',
    'auto_mode_environment': [],
    'pr_gate': {'enabled': True, 'branches': ['main', 'master', 'production'], 'repos': '*', 'reviewers': [],
                'trust_codex_bot': False, 'allow_single_on_unavailable': False, 'test_commands': {}},
    'routing': {'claude_week_limit_pct': 80},
    'codex': {'models': {}, 'pin_memories_off': False},
    'learning': {'retention_days': 90},
}
_CONFIG = None
_CONFIG_ERROR = None


def tilde(path):
    """path with the home folder written as ~, for messages and commands shown to people."""
    p = os.path.abspath(os.path.expanduser(path))
    return '~' + p[len(HOME):] if p == HOME or p.startswith(HOME + os.sep) else p


def kit_cmd(rel, interpreter=None):
    """A shell command whose absolute kit script path is always one literal argument."""
    path = shlex.quote(os.path.abspath(os.path.expanduser(os.path.join(CORE, rel))))
    if interpreter is None:
        interpreter = 'python3' if rel.endswith('.py') else ('bash' if rel.endswith('.sh') else '')
    return (interpreter + ' ' + path).strip()


def _is_text(value):
    return isinstance(value, str)


def _is_switch(value):
    return isinstance(value, bool)


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_texts(value):
    return isinstance(value, str) or isinstance(value, list) and all(isinstance(member, str) for member in value)


def _is_text_map(value):
    return isinstance(value, dict) and all(isinstance(member, str) for member in value.values())


def _is_supabase(value):
    return _is_text_map(value) or _is_texts(value)


def _is_argv(value):
    return isinstance(value, list) and all(isinstance(a, str) for a in value)


def _is_argv_map(value):
    return isinstance(value, dict) and all(_is_argv(argv) for argv in value.values())


TEXT = ('a string', _is_text)
SWITCH = ('true or false', _is_switch)
NUMBER = ('a number', _is_number)
TEXTS = ('a string or a list of strings', _is_texts)
# an object whose values have one shape: (what it is, its check, the shape of each value)
MODEL_MAP = ('an object of role to model name', _is_text_map, TEXT)
ARGV_MAP = ('an object of owner/repo to a list of argument strings', _is_argv_map,
            ('a list of argument strings', _is_argv))
SUPABASE = ('an object of project ref to note, or a list of project refs', _is_supabase, ('a string (the note)', _is_text))
# Every key the kit reads from local/config.json (grep config().get across bin/ and claude/hooks/), with the JSON shape
# it must have. A dict here is an object whose listed keys have those shapes; other keys in it are left alone. A value
# of another shape, or a list member that is not a string, is a config error: config_error() names it and the guards
# deny exactly as for a file that is not JSON. Unknown top-level keys are ignored.
CONFIG_TYPES = {
    'user_name': TEXT,
    'projects_root': TEXT,
    'protected_dirs': TEXTS,
    'protected_supabase': SUPABASE,
    'gated_models': TEXTS,
    'stop_hook': SWITCH,
    'icloud_warning': SWITCH,
    'spend_limit_usd': NUMBER,
    'permission_mode': TEXT,
    'auto_mode_environment': TEXTS,
    'pr_gate': {'enabled': SWITCH, 'branches': TEXTS, 'repos': TEXTS, 'reviewers': TEXTS, 'trust_codex_bot': SWITCH,
                'allow_single_on_unavailable': SWITCH,
                'test_commands': ARGV_MAP},
    'routing': {'claude_week_limit_pct': NUMBER},
    'codex': {'models': MODEL_MAP, 'pin_memories_off': SWITCH},
    'learning': {'retention_days': NUMBER},
}


def _json_kind(value):
    if value is None:
        return 'null'
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, (int, float)):
        return 'a number' if math.isfinite(value) else '%s (not a JSON number)' % value
    return {str: 'a string', list: 'a list', dict: 'an object'}.get(type(value), type(value).__name__)


def config_type_errors(mine):
    """[(key path, what it holds, the shape it needs)] for every setting in mine (a parsed config object) whose JSON
    shape differs from CONFIG_TYPES, in file order."""
    errors = []

    def check(path, value, shape):
        if isinstance(shape, dict):
            if not isinstance(value, dict):
                errors.append((path, _json_kind(value), 'an object'))
                return
            for key, item in value.items():
                if key in shape:
                    check(path + '.' + key, item, shape[key])
            return
        need, fits = shape[:2]
        if fits(value):
            return
        if shape is TEXTS and isinstance(value, list):  # name the first member that is not a string
            member = next(k for k, m in enumerate(value) if not isinstance(m, str))
            errors.append(('%s[%d]' % (path, member), _json_kind(value[member]), 'a string'))
        elif len(shape) > 2 and isinstance(value, dict):  # an object of the right kind: name the value that is not
            key = next(k for k, m in value.items() if not shape[2][1](m))
            name = key if re.fullmatch(r'[\w./@-]{1,80}', key) else json.dumps(key[:80])  # one line, however it is named
            check('%s.%s' % (path, name), value[key], shape[2])
        else:
            errors.append((path, _json_kind(value), need))

    for key, value in mine.items():
        if key in CONFIG_TYPES:
            check(key, value, CONFIG_TYPES[key])
    return errors


class _Pairs(dict):
    """A JSON object of local/config.json that remembers the keys it was given more than once."""
    repeated = ()


def _pairs(items):
    obj = _Pairs(items)
    keys = [key for key, _ in items if not key.startswith('_')]  # _ keys are comments: give them as often as you like
    if len(keys) != len(set(keys)):
        obj.repeated = tuple(dict.fromkeys(key for key in keys if keys.count(key) > 1))
    return obj


def repeated_key(value, path=''):
    """The first key path a parsed config gives more than once (pr_gate.enabled), outer objects first; else None.
    JSON lets the last value win silently, so which one the user meant is unknown: a config error like a wrong type."""
    if isinstance(value, _Pairs):
        if value.repeated:
            return path + value.repeated[0]
        for key, item in value.items():
            found = repeated_key(item, path + key + '.')
            if found:
                return found
    elif isinstance(value, list):
        for item in value:
            found = repeated_key(item, path)
            if found:
                return found
    return None


def config(reload=False):
    """DEFAULTS merged with LOCAL/config.json (one level deep for dict values). A list-valued key given as one string
    becomes a one-item list (protected_dirs: "exports" is ["exports"]). A setting of the wrong shape (CONFIG_TYPES)
    keeps its default here, for the advisory hooks, and makes config_error() name it, for the guards. Never raises."""
    global _CONFIG, _CONFIG_ERROR
    if _CONFIG is not None and not reload:
        return _CONFIG
    out = json.loads(json.dumps(DEFAULTS))
    _CONFIG_ERROR = None
    try:
        with open(CONFIG_PATH, encoding='utf-8') as fh:
            mine = json.load(fh, object_pairs_hook=_pairs)
    except FileNotFoundError:
        mine = {}  # no config at all: the defaults
        if os.path.lexists(CONFIG_PATH):
            _CONFIG_ERROR = 'is a link to a file that does not exist'
    except ValueError as exc:  # not JSON, or not UTF-8
        mine, _CONFIG_ERROR = {}, 'is not valid JSON (%s)' % str(exc).splitlines()[0][:120]
    except OSError as exc:
        mine, _CONFIG_ERROR = {}, 'cannot be read (%s)' % (exc.strerror or type(exc).__name__)
    if not isinstance(mine, dict):
        mine, _CONFIG_ERROR = {}, 'is not a JSON object'
    wrong = config_type_errors(mine)
    if wrong:  # a setting of the wrong JSON shape: the guards deny, naming it and the shape it needs
        path, holds, need = wrong[0]
        more = ' (and %d more setting%s of the wrong shape)' % (len(wrong) - 1, 's' * (len(wrong) > 2)) \
            if len(wrong) > 1 else ''
        _CONFIG_ERROR = ('sets %s to %s%s' % (path, holds, more), 'Set %s to %s' % (path, need))
    twice = repeated_key(mine)
    if twice:  # JSON keeps the last value of a repeated key silently: the guards deny until one is left
        _CONFIG_ERROR = ('gives the key %s twice' % twice, 'Keep one %s and delete the other' % twice)
    for key, value in (mine.items() if isinstance(mine, dict) else []):
        if key.startswith('_'):
            continue
        if isinstance(DEFAULTS.get(key), list) and isinstance(value, str):
            value = [value]  # one string is a one-item list for every reader, never a run of characters
        if key == 'protected_dirs' and isinstance(value, list):
            # A malformed sibling must not erase paths the user explicitly protected.
            value = [entry for entry in value if isinstance(entry, str) and entry.strip()]
        if key in DEFAULTS and not _fits(key, value):
            continue  # a malformed setting keeps its default instead of crashing or switching off a guard
        if key == 'pr_gate':
            value = {k: v for k, v in value.items()
                     if k not in DEFAULTS[key] or (k == 'repos' and isinstance(v, (str, list)))
                     or _fits_default(DEFAULTS[key][k], v)}
        if isinstance(out.get(key), dict) and isinstance(value, dict):
            out[key] = dict(out[key], **value)
        else:
            out[key] = value
    _CONFIG = out
    return out


CONFIG_UNREADABLE = ('%s %s, so the guards cannot tell which folders, databases and models it protects; this call is '
                     'denied. %s; editing it with the file tools is allowed.')


def config_error():
    """For the guards (guard.py, budget.py, the Codex pre-bash and pre-patch modes): one line naming local/config.json,
    why it cannot be used and the repair, when it exists but is not a readable JSON object or a setting in it has the
    wrong shape (CONFIG_TYPES); else None. The advisory hooks ignore it and run on the defaults."""
    config()
    if _CONFIG_ERROR is None:
        return None
    if isinstance(_CONFIG_ERROR, tuple):  # a setting of the wrong shape: name it and the shape it needs
        what, repair = _CONFIG_ERROR
        return CONFIG_UNREADABLE % (CONFIG_PATH, what, repair + ' (README, Config reference)')
    return CONFIG_UNREADABLE % (CONFIG_PATH, _CONFIG_ERROR,
                                'Fix the file (check it with: python3 -m json.tool %s)' % shlex.quote(CONFIG_PATH))


def is_config_file(path, cwd=None):
    """True when a file-tool path is local/config.json itself (as written or through links): the one write a guard
    lets through while that file is broken, so it can be repaired."""
    full = os.path.abspath(os.path.join(cwd or os.getcwd(), os.path.expanduser(str(path))))
    return full == os.path.abspath(CONFIG_PATH) or os.path.realpath(full) == os.path.realpath(CONFIG_PATH)


def _fits(key, value):
    """Known config keys keep their default on a type error. List-valued settings given as one string reach this as a
    one-item list (config() wraps them first)."""
    if key == 'protected_supabase':
        return isinstance(value, dict) or _fits_default([], value)
    return _fits_default(DEFAULTS[key], value)


def _fits_default(default, value):
    """Only a boolean false disables a policy switch; malformed nested values retain safe defaults."""
    if isinstance(default, bool):
        return isinstance(value, bool)
    if isinstance(default, (int, float)):
        return _is_number(value)
    if isinstance(default, list):
        return (isinstance(value, str) and bool(value.strip()) or isinstance(value, list)
                and all(isinstance(member, str) and bool(member.strip()) for member in value))
    return isinstance(value, type(default))


def user():
    return str(config().get('user_name') or '').strip() or 'the user'


def review_test_command(slug):
    """Configured full-suite argv for a repo. Missing or malformed configuration cannot supply test evidence."""
    gate = config().get('pr_gate') or {}
    commands = gate.get('test_commands')
    normalized = {key.lower(): value for key, value in commands.items() if isinstance(key, str)} if isinstance(commands, dict) else {}
    command = normalized.get(slug.lower())
    if isinstance(command, list) and command and all(isinstance(a, str) and a.strip() and '\x00' not in a for a in command):
        return command[:]
    return None


def protected_re():
    """Regex matching a configured protected folder as a whole path component; never matches when none are set."""
    names = []
    for d in config().get('protected_dirs') or []:
        d = str(d).strip().rstrip('/')
        if d:
            names.append(re.escape(os.path.basename(os.path.expanduser(d))))
    if not names:
        return re.compile(r'(?!x)x')
    return re.compile(r'(^|[/=:])(' + '|'.join(sorted(set(names))) + r')(/|$)')


MALFORMED_INPUT = 'The hook input is not valid JSON, so this call cannot be checked; it is denied.'
TOO_LARGE_INPUT = 'The hook input is too large to check (over %d MiB), so this call is denied.'
# Seconds Codex gives each agent-core hook (bin/build.py writes them into hooks.json). The adapter stops its own work
# CODEX_ADAPTER_MARGIN seconds earlier, so a slow guard ends in a deny the adapter prints, not in Codex's kill.
CODEX_HOOK_TIMEOUTS = {'pre-bash': 10, 'pre-patch': 10, 'session-start': 15, 'prompt': 10, 'stop': 10}
CODEX_ADAPTER_MARGIN = 1.5
MAX_HOOK_INPUT = 16 * 2 ** 20  # bytes of hook JSON read before parsing (file writes and patches carry content)
MAX_GUARD_INPUT = 2 * 2 ** 20  # the shell, agent and SQL guard (a command over 200,000 characters is refused anyway)


class InputTooLarge(ValueError):
    pass


def read_hook_input(limit=MAX_HOOK_INPUT):
    """The hook's JSON from stdin, read up to limit bytes and only then parsed: InputTooLarge past the bound,
    ValueError when it is not JSON."""
    import sys as real_sys  # the module itself, even where a caller has replaced common.sys
    stream = getattr(real_sys.stdin, 'buffer', real_sys.stdin)
    raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise InputTooLarge('hook input over %d bytes' % limit)
    return json.loads(raw.decode('utf-8') if isinstance(raw, bytes) else raw)


def deny_json(reason):
    """A PreToolUse deny decision in Claude Code's format, which Codex reads too."""
    return json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
                                              'permissionDecisionReason': 'agent-core: ' + reason}})


PROTECTED_MSG = ('This writes to a protected folder (protected_dirs in config), which is read-only unless %s says '
                 'otherwise. Prove the change on a scratch copy first.')


def _fold(text):
    return text.lower() if sys.platform == 'darwin' else text  # macOS volumes ignore case


HARDLINK_MSG = ('This file has %d hard links, so a protected folder (protected_dirs in config) may hold the same file '
                'under another name, and this write would change it there too; it is denied. Write a copy and move it '
                'over the name instead (cp FILE FILE.new, change FILE.new, mv FILE.new FILE): that leaves the other '
                'names alone.')


def linked_elsewhere(path, cwd=None):
    """The number of names of the existing regular file at path (links followed) when it has more than one and
    protected_dirs names any folder, else 0. A write through one name of a hard-linked file changes every name, and the
    other names cannot be found without searching the disk, so such a write is refused while folders are protected."""
    if not any(os.path.expandvars(str(d).strip()).rstrip('/') not in ('', '~', '/')
               for d in config().get('protected_dirs') or []):
        return 0
    try:
        info = os.stat(os.path.abspath(os.path.join(cwd or os.getcwd(), os.path.expanduser(str(path)))))
    except (OSError, ValueError):
        return 0
    return info.st_nlink if stat.S_ISREG(info.st_mode) and info.st_nlink > 1 else 0


def protected_hit(path, cwd=None, ancestor=False, literal=False):
    """True when a file tool or patch path is, or sits in, a folder from config protected_dirs. The path is checked as
    written (made absolute against cwd) and canonically (symlinks resolved), so a link into a protected folder counts.
    A bare name matches that run of path components anywhere; an absolute or ~ entry matches by prefix, also through
    its own symlinks. ancestor: a path that holds a protected entry counts too (deleting or moving a parent).
    literal: a leading ~ is a folder name, as Codex's apply_patch opens it, not the home folder."""
    names, roots = [], set()
    for d in config().get('protected_dirs') or []:
        d = os.path.expandvars(str(d).strip()).rstrip('/')
        if not d or d in ('~', '/'):
            continue
        full = os.path.expanduser(d)
        if os.path.isabs(full):
            roots.update({_fold(os.path.normpath(full)), _fold(os.path.realpath(full))})
        else:
            names.append(_fold(os.path.normpath(d)).split(os.sep))
    if not names and not roots:
        return False
    path = str(path) if literal else os.path.expanduser(str(path))
    full = os.path.abspath(os.path.join(cwd or os.getcwd(), path))
    for p in {_fold(os.path.normpath(full)), _fold(os.path.realpath(full))}:
        parts = p.split(os.sep)
        if any(parts[i:i + len(n)] == n for n in names for i in range(len(parts))):
            return True
        for q in roots:
            if p == q or p.startswith(q.rstrip(os.sep) + os.sep) or (ancestor and q.startswith(p.rstrip(os.sep) + os.sep)):
                return True
    return False


HEADER = ('<!-- Generated by {kit}/bin/build.py from local/AGENTS.md + adapters/{a}.md. Changes belong in '
          'local/AGENTS.md (through /learn) or local/{a}.md, followed by: bash {kit}/install.sh --sync -->\n\n')


def render(text):
    """Fill the kit placeholders in shipped markdown: {{KIT}} is the kit folder (with ~), {{USER}} the user's name."""
    name = user()
    if name == 'the user':  # no name set: "The user" where the placeholder starts a sentence or a line
        text = re.sub(r'(^\s*(?:[-*|#]\s*)*|[.!?:]\s+)\{\{USER\}\}', lambda m: m.group(1) + 'The user', text, flags=re.M)
    return text.replace('{{KIT}}', tilde(CORE)).replace('{{USER}}', name)


def log_error(where, exc):
    try:
        private_dir(LEARN)
        with private_open(ERRLOG) as fh:
            fh.write('%s %s %r\n' % (time.strftime('%Y-%m-%dT%H:%M:%S'), where, exc))
    except Exception:
        pass


def read(path):
    with open(path, encoding='utf-8', errors='replace') as fh:
        return fh.read()


# ---------------------------------------------------------------- redaction (PR comments and the learning loop)

REDACTED = '[REDACTED]'
# Match the complete literal after a credential name, including dots and quoted whitespace.
NAMED_SECRET = re.compile(
    r"""(?P<prefix>\b(?P<name>(?:[\w.-]{1,64}[_-]|_?[a-zA-Z]{1,32}(?=[A-Z])|_|(?i:api|access|refresh|client|private|db))?(?i:token|secret|password|passwd|passphrase|pwd|auth|credentials?|key))\b["']?[ \t]*[:=][ \t\r\n]*)"""
    r"""(?:(?P<ticks>`{1,16})(?P<code>[\s\S]*?)(?:(?<!`)(?P=ticks)(?!`)|$)|"(?P<double>(?:\\.|[^"\\])*)(?:"|$)|'(?P<single>(?:\\.|[^'\\])*)(?:'|$)|(?P<bare>(?:\\[\s\S]|[^\s`\\]|\\$)+))""")
# Standalone credential shapes which need no assignment name.
SECRET_PATTERNS = [
    (re.compile(r'-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----'
                r'(?:.{0,10000}?-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----|(?:[ \t]*\n[A-Za-z0-9+/=]{20,}[ \t]*)*)', re.S),
     REDACTED),
    (re.compile(r'(?<![A-Za-z0-9])github_pat_[A-Za-z0-9_]{20,}'), REDACTED),
    (re.compile(r'(?<![A-Za-z0-9])gh[pousr]_[A-Za-z0-9]{20,}'), REDACTED),
    (re.compile(r'(?<![A-Za-z0-9])sk-(?:ant-)?[A-Za-z0-9_-]{20,}'), REDACTED),
    (re.compile(r'(?<![A-Z0-9])(?:AKIA|ASIA)[0-9A-Z]{16}(?![A-Z0-9])'), REDACTED),
    (re.compile(r'(?<![A-Za-z0-9])xox[a-zA-Z]-[A-Za-z0-9-]{10,}'), REDACTED),
    (re.compile(r'\bbearer\s+[A-Za-z0-9._~+/=-]{20,}', re.I), 'Bearer ' + REDACTED),
    (re.compile(r'(?<=://)[^/\s:@]*:[^/\s@]+(?=@)'), REDACTED),
    (re.compile(r'(?<=://)(?=[^/\s:@]*\d)(?=[^/\s:@]*[A-Za-z])[^/\s:@]{16,}(?=@)'), REDACTED),
    # token shapes by their documented prefixes: a JWT (header.payload.signature), Stripe secret, restricted and
    # webhook keys, GitLab tokens, npm tokens, Google API keys, OAuth access tokens and client secrets, Telegram bot
    # tokens, Slack app tokens
    (re.compile(r'(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{8,}\.ey[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*'), REDACTED),
    (re.compile(r'(?<![A-Za-z0-9])(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{10,}'), REDACTED),
    (re.compile(r'(?<![A-Za-z0-9])whsec_[A-Za-z0-9+/=]{20,}'), REDACTED),
    (re.compile(r'(?<![A-Za-z0-9])gl(?:pat|dt|rt|ptt|soat|cbt|oas|ft|imt|agent|wt|ffct)-[A-Za-z0-9_-]{20,}'), REDACTED),
    (re.compile(r'(?<![A-Za-z0-9])npm_[A-Za-z0-9]{36,}'), REDACTED),
    (re.compile(r'(?<![A-Za-z0-9_-])AIza[0-9A-Za-z_-]{35}'), REDACTED),
    (re.compile(r'(?<![A-Za-z0-9])(?:ya29\.|GOCSPX-)[0-9A-Za-z_-]{20,}'), REDACTED),
    (re.compile(r'(?:(?<=/bot)|(?<![A-Za-z0-9:]))\d{6,12}:AA[A-Za-z0-9_-]{30,}'), REDACTED),  # also in .../bot<token>/
    (re.compile(r'(?<![A-Za-z0-9])xapp-\d-[A-Za-z0-9-]{10,}'), REDACTED),
    # webhook URLs carry their secret in the path
    (re.compile(r'(?i)(https?://hooks\.slack\.com/(?:services|workflows|triggers)/)[A-Za-z0-9/_-]+'), r'\1' + REDACTED),
    (re.compile(r'(?i)(https?://(?:[\w-]+\.)?discord(?:app)?\.com/api/webhooks/)[0-9]+/[A-Za-z0-9_-]+'),
     r'\1' + REDACTED),
]
# Credentials in a command line or a header, whose value follows a flag, a space or a scheme rather than '=' or ':'.
# The first group is kept, the last is replaced.
_VALUE = r"""("[^"\n]*"|'[^'\n]*'|[^\s"'`;|&<>]+)"""
SECRET_ARGS = [
    # a credential flag and its value after a space: --password X, --api-key X, --token X, --client-secret X
    re.compile(r'(?<![\w-])(--(?:[A-Za-z0-9]+[-_])*(?i:password|passwd|passphrase|pwd|pass|token|secret|api[-_]?key|'
               r'(?:secret|private|access)[-_]?key|auth|credentials?)\s+)(?!-)' + _VALUE),
    # registry logins: docker login -p <password> (podman, nerdctl, buildah, skopeo, helm registry, oras)
    re.compile(r'(\b(?:docker|podman|nerdctl|buildah|skopeo|helm|oras)\b[^\n;|&]*?\blogin\b[^\n;|&]*?\s-p\s*)(?!-)'
               + _VALUE),
    # archive passwords: zip/unzip/zipcloak -P <password>, 7z -p<password>
    re.compile(r'(\b(?:zip|unzip|zipcloak)\b[^\n;|&]*?\s-P\s*)(?!-)' + _VALUE),
    re.compile(r'(\b7z[a-z]?\b[^\n;|&]*?\s-p)(?=\S)' + _VALUE),
    # a Cookie header's name=value pairs
    re.compile(r'''(?i)(\b(?:set-)?cookie["']?\s*:\s*)([^"'\n]*=[^"'\n]+)'''),
    # MySQL and MariaDB clients: -p<password>, attached
    re.compile(r'(\b(?:mysql[\w-]*|mariadb[\w-]*)\b[^\n;|&]*?\s-p)(?=\S)' + _VALUE),
    # sshpass -p <password>; openssl -passin/-passout pass:<password>
    re.compile(r'(\bsshpass\b[^\n;|&]*?\s-p\s*)' + _VALUE),
    re.compile(r'(?i)(-pass(?:in|out)\s+pass:)' + _VALUE),
    # curl -u user:password (also -U, --user, --proxy-user; attached or after = or a space): the password part
    re.compile(r"""(\bcurl\b[^\n;|&]*?\s(?:-u|-U|--user|--proxy-user)(?:\s+|=)?["']?[^\s:"']*:)([^\s"']+)"""),
    # an Authorization header, whatever its scheme: Basic, Digest, Token, ... (Bearer is a shape above as well)
    re.compile(r"""(?i)(\b(?:proxy-)?authorization["']?\s*[:=]\s*["']?(?:[a-z][\w-]*\s+)?)([^\s"',;]{6,})"""),
]
# Basic credentials anywhere: base64 of user:password
BASIC_TOKEN = re.compile(r'(?i)(\bbasic\s+)([A-Za-z0-9+/]{8,}={0,2})(?![A-Za-z0-9+/=])')
NOT_SECRET_VALUES = ('true', 'false', 'null', 'none', 'yes', 'no', 'required', 'optional')


def _secret_like(value):
    """A value after a bare auth: or key: that reads as a credential, not a word: a digit, a capital after the first
    letter, a symbol, or 16 characters or more."""
    return bool(re.search(r'\d|[^A-Za-z]', value) or re.search(r'[A-Z]', value[1:]) or len(value) >= 16)


def redact(text):
    """(text with everything that looks like a secret replaced by [REDACTED], how many were replaced). A review is
    written by a model that has read the whole diff, so it can quote a token the diff contains."""
    total = 0
    def named(match):
        nonlocal total
        group = match.lastgroup
        value = match.group(group)
        name = match['name'].lower()
        if value == REDACTED:
            return match[0]
        if group == 'bare':
            if name in ('key', 'token') and re.fullmatch(r"[A-Za-z_][\w.]*\.get\(['\"][^'\"]+['\"]\)", value):
                return match[0]
            if name == 'key' and re.fullmatch(r"(?:[\w.-]+/)+[\w.-]+\.(?:py|tsx?|jsx?)", value.rstrip('.')):
                return match[0]
            if value.lower().rstrip('.,;') in NOT_SECRET_VALUES:
                return match[0]
            if name.endswith('pwd') and value[:1] in ('/', '~', '$', '.'):
                return match[0]  # PWD=/some/folder is the working folder
            if name in ('auth', 'key') and '=' not in match['prefix'] and not _secret_like(value.rstrip('.,;:)')):
                return match[0]  # prose: "fix auth: token refresh", "the primary key: id"
        total += 1
        start, end = match.span(group)
        return match[0][:start - match.start()] + REDACTED + match[0][end - match.start():]

    def arg(match):
        nonlocal total
        value = match.group(match.lastindex).strip('"\'')
        if value in ('', REDACTED) or value.lower() in NOT_SECRET_VALUES:
            return match[0]
        total += 1
        return match.group(1) + REDACTED

    def basic(match):
        nonlocal total
        try:
            decoded = base64.b64decode(match.group(2) + '=' * (-len(match.group(2)) % 4), validate=True)
        except (ValueError, binascii.Error):
            return match[0]
        try:
            pair = decoded.decode('utf-8')
        except UnicodeDecodeError:
            return match[0]
        if ':' not in pair or not pair.isprintable():  # user:password, not a word that happens to decode
            return match[0]
        total += 1
        return match.group(1) + REDACTED
    for pattern, replacement in SECRET_PATTERNS:
        text, n = pattern.subn(replacement, text)
        total += n
    for pattern in SECRET_ARGS:
        text = pattern.sub(arg, text)
    text = BASIC_TOKEN.sub(basic, text)
    text = NAMED_SECRET.sub(named, text)
    return text, total


KEEP_UNREDACTED = ('id', 'ts', 'kind', 'tool', 'score', 'session')


def redact_record(rec):
    """A learning record with every string field (nested ones too) passed through redact(); ids and stamps stay."""
    def walk(value):
        if isinstance(value, str):
            return redact(value)[0]
        if isinstance(value, list):
            return [walk(v) for v in value]
        if isinstance(value, dict):
            return dict((k, walk(v)) for k, v in value.items())
        return value
    return dict((k, v if k in KEEP_UNREDACTED else walk(v)) for k, v in rec.items())


# ---------------------------------------------------------------- private learning files and retention

def private_dir(path):
    """A folder only the user can open (0700), whatever the umask."""
    os.makedirs(path, mode=0o700, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def private_open(path, mode='a'):
    """A text file only the user can read (0600), created that way, whatever the umask."""
    flags = os.O_WRONLY | os.O_CREAT | (os.O_APPEND if mode == 'a' else os.O_TRUNC)
    fd = os.open(path, flags, 0o600)
    os.fchmod(fd, 0o600)
    return os.fdopen(fd, mode, encoding='utf-8')


def retention_days():
    """config learning.retention_days (default 90): captured signals and review bundles older than this are purged.
    0 keeps them forever."""
    value = (config().get('learning') or {}).get('retention_days')
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        return DEFAULTS['learning']['retention_days']
    return int(value)


def purge_expired(now=None):
    """Drop inbox records and review bundles older than retention_days(). Returns (records, review folders) removed."""
    days = retention_days()
    if not days:
        return 0, 0
    cutoff = (now or time.time()) - days * 86400
    stamp = time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(cutoff))
    records = folders = 0
    for fn in sorted(os.listdir(INBOX)) if os.path.isdir(INBOX) else []:
        if not fn.endswith('.jsonl') or not re.match(r'^\d{4}-\d{2}', fn) or fn[:7] > stamp[:7]:
            continue  # a month that starts after the cutoff holds nothing old
        path = os.path.join(INBOX, fn)
        try:
            lines = _nonblank_lines(path)
        except OSError:
            continue
        kept = []
        for line in lines:
            try:
                ts = str(json.loads(line).get('ts') or fn[:7] + '-01')
            except (ValueError, AttributeError):
                ts = fn[:7] + '-01'
            if ts >= stamp:
                kept.append(line)
        if len(kept) == len(lines):
            continue
        records += len(lines) - len(kept)
        if kept:
            tmp = path + '.tmp'
            with private_open(tmp, 'w') as fh:
                fh.write(''.join(l if l.endswith('\n') else l + '\n' for l in kept))
            os.replace(tmp, path)
        else:
            os.unlink(path)
    review = os.path.join(LEARN, 'review')
    for name in sorted(os.listdir(review)) if os.path.isdir(review) else []:
        if re.match(r'^\d{4}-\d{2}-\d{2}', name) and name[:10] < stamp[:10] and os.path.isdir(os.path.join(review, name)):
            shutil.rmtree(os.path.join(review, name), ignore_errors=True)
            folders += 1
    return records, folders


def _nonblank_lines(path):
    with open(path, encoding='utf-8', errors='replace') as fh:
        return [l for l in fh if l.strip()]


# ---------------------------------------------------------------- install journal (rollback of a failed install)

JOURNAL_INDEX = 'journal.jsonl'
_JOURNALED = {}


def _journal_seen(jdir):
    seen = _JOURNALED.get(jdir)
    if seen is None:
        seen = set()
        try:
            with open(os.path.join(jdir, JOURNAL_INDEX), encoding='utf-8') as fh:
                for line in fh:
                    try:
                        seen.add(json.loads(line)['path'])
                    except (ValueError, KeyError, TypeError):
                        pass
        except OSError:
            pass
        _JOURNALED[jdir] = seen
    return seen


def _journal_add(jdir, entry):
    with open(os.path.join(jdir, JOURNAL_INDEX), 'a', encoding='utf-8') as fh:
        fh.write(json.dumps(entry) + '\n')
    _journal_seen(jdir).add(entry.get('path'))


def journal_before(path):
    """Before an install step changes path, keep what is there now in this run's journal (AGENT_CORE_JOURNAL), once
    per path, so a failed install can put it back: the file's bytes and mode, a symlink's target, or that nothing was
    there (folders the run creates included). Without a journal this does nothing."""
    jdir = os.environ.get('AGENT_CORE_JOURNAL')
    if not jdir:
        return
    path = os.path.abspath(path)
    seen = _journal_seen(jdir)
    missing, parent = [], os.path.dirname(path)
    while parent and parent != os.path.dirname(parent) and not os.path.lexists(parent):
        missing.append(parent)
        parent = os.path.dirname(parent)
    for d in reversed(missing):
        if d not in seen:
            _journal_add(jdir, {'path': d, 'kind': 'absent'})
    if path in seen:
        return
    if os.path.islink(path):
        entry = {'path': path, 'kind': 'link', 'target': os.readlink(path)}
    elif os.path.isfile(path):
        os.makedirs(os.path.join(jdir, 'files'), exist_ok=True)
        copy = '%d-%d' % (os.getpid(), len(seen))
        with open(path, 'rb') as src, open(os.path.join(jdir, 'files', copy), 'wb') as dst:
            dst.write(src.read())
        entry = {'path': path, 'kind': 'file', 'copy': copy, 'mode': os.stat(path).st_mode & 0o7777}
    elif os.path.isdir(path):
        entry = {'path': path, 'kind': 'dir'}
    else:
        entry = {'path': path, 'kind': 'absent'}
    _journal_add(jdir, entry)


def journal_move(src, dst):
    """Before a whole file or folder moves (into a backup): note the move, so a rollback moves it back."""
    jdir = os.environ.get('AGENT_CORE_JOURNAL')
    if not jdir:
        return
    journal_before(dst)  # records the backup folders the move creates
    _journal_add(jdir, {'path': '%s -> %s' % (src, dst), 'kind': 'move', 'src': os.path.abspath(src),
                        'dst': os.path.abspath(dst)})


def count_lines(text):
    return text.count('\n') + (1 if text and not text.endswith('\n') else 0)


def build_text(adapter):
    """The generated global instructions for a tool. Raises OSError when the rulebook is missing (run install.sh)."""
    core = read(RULEBOOK).rstrip('\n') + '\n'
    ad = read(os.path.join(CORE, 'adapters', adapter + '.md'))
    mine = os.path.join(LOCAL, adapter + '.md')
    extra = ('\n' + read(mine).strip('\n') + '\n') if os.path.isfile(mine) else ''
    return render(HEADER.format(a=adapter, kit=tilde(CORE)) + core + ad.rstrip('\n') + '\n' + extra)


def instruction_kind(path, text=None):
    """Return (kind, line budget) for an instruction file, or (None, None)."""
    p = os.path.abspath(path)
    base = os.path.basename(p)
    if p == os.path.abspath(RULEBOOK):
        return 'core', BUDGETS['core']
    if (p.startswith(os.path.join(os.path.abspath(CORE), 'adapters') + os.sep) and p.endswith('.md')) or \
            p in (os.path.join(LOCAL, 'claude.md'), os.path.join(LOCAL, 'codex.md')):
        return 'adapter', BUDGETS['adapter']
    if (os.sep + os.path.join('.claude', 'rules') + os.sep) in p and p.endswith('.md'):
        return 'rule', BUDGETS['rule']
    if base in ('AGENTS.md', 'GEMINI.md'):
        return 'agents', BUDGETS['agents']
    if base in ('CLAUDE.md', 'CLAUDE.local.md'):
        if text is not None and re.search(r'^\s*@\S*AGENTS\.md\s*$', text, re.M):
            return 'claude_adapter', BUDGETS['claude_adapter']
        return 'claude_full', BUDGETS['claude_full']
    return None, None


_LOG_ALWAYS = (r"(build status|project status|current status|status updates?|progress log|changelog|change log|"
               r"session log|session notes|work log|build log|dev log|done so far|recent changes|recent work|"
               r"what'?s done|what'?s new|latest updates?)")
_LOG_BARE = r"(status|progress|done|completed|in progress)"
LOG_HEADING = re.compile(r"^\s{0,3}#{1,6}\s*(" + _LOG_ALWAYS + r"\b.*|" + _LOG_BARE +
                         r"\s*(\(.*\)|\d{4}-\d\d(-\d\d)?.*)?)\s*$", re.I)
DATED_ENTRY = re.compile(r"^\s*([-*+]\s+|\d+[.)]\s+)?(\*\*|__)?[\[(]?20\d\d-\d\d-\d\d\b.*\b(added|fixed|shipped|merged|"
                         r"landed|implemented|completed|done|wired|migrated|deployed|released|refactored|rewrote|removed|"
                         r"now (sets|uses|has|runs|supports))\b", re.I)
STATUS_MARK = re.compile(r"(✅|☑|✔|\bDONE\b|\bWIP\b|\bNOT (YET )?(MERGED|DONE|PROVISIONED|SHIPPED)\b|\bIN PROGRESS\b)")


def log_signals(lines):
    """Split lines into (log headings, dated progress entries, status marks), ignoring code fences."""
    heads, dated, marks = [], [], []
    in_code = False
    for line in lines:
        if line.strip().startswith('```'):
            in_code = not in_code
            continue
        if in_code:
            continue
        if LOG_HEADING.match(line):
            heads.append(line)
        elif DATED_ENTRY.search(line):
            dated.append(line)
        elif STATUS_MARK.search(line):
            marks.append(line)
    return heads, dated, marks


def log_entry(lines):
    """The first log-shaped line among added lines (a log heading, 2+ dated entries, or 3+ dated/status lines)."""
    heads, dated, marks = log_signals(lines)
    if heads or len(dated) >= 2 or len(dated) + len(marks) >= 3:
        return (heads + dated + marks)[0].strip()[:120]
    return None


def added_lines(old, new):
    pool = Counter(old.splitlines())
    out = []
    for line in new.splitlines():
        if pool.get(line, 0) > 0:
            pool[line] -= 1
        else:
            out.append(line)
    return out


START_CORRECTION = re.compile(
    r"^\W*(no(?!\s+(problem|worries|need|rush|thanks|idea|doubt))\b|nope\b|wrong\b|stop (it|that|doing)\b|"
    r"not (that|this|what)\b|that'?s not\b|thats not\b|i said\b|i told you\b|i asked\b|why (did|are|would) you\b|"
    r"revert\b|undo\b|hay\u0131r\b|yanl\u0131\u015f\b|dur\b|no hagas\b)", re.I)
ANY_CORRECTION = re.compile(
    r"\b(wrong|incorrect|not what i (asked|wanted|said)|that'?s not (it|right|what)|you (forgot|missed|ignored|broke|"
    r"deleted|skipped)|i (already )?(said|told you|asked)|again\?|still (broken|wrong|failing)|didn'?t (i|you)|"
    r"why did you|stop doing|you keep)\b", re.I)
FRUSTRATION = re.compile(r"\b(fuck\w*|shit\w*|wtf|ffs|bullshit|damn it|goddamn)\b", re.I)
STRONG_STANDING = re.compile(r"\b(from now on|going forward|remember (this|that)|don'?t ever|never again|for future reference|note for next time)\b", re.I)
STANDING = re.compile(r"\b(always|never|every time)\b", re.I)


def score_prompt(text):
    """Heuristic score for 'this prompt corrects the agent'. 2 or more gets logged."""
    t = (text or '').strip()
    if not t or t.startswith('/') or t.startswith('<'):
        return 0, []
    score, sig = 0, []
    if START_CORRECTION.search(t[:80]):
        score += 2
        sig.append('starts-with-correction')
    hits = set(m.group(0).lower() for m in ANY_CORRECTION.finditer(t))
    if hits:
        score += min(len(hits), 2)
        sig.append('correction x%d' % len(hits))
    if FRUSTRATION.search(t):
        score += 2
        sig.append('frustration')
    if STRONG_STANDING.search(t):
        score += 2
        sig.append('standing-instruction')
    elif STANDING.search(t):
        score += 1
        sig.append('always-never')
    if len(re.findall(r'\b[A-Z]{4,}\b', t)) >= 3 or '!!' in t:
        score += 1
        sig.append('emphasis')
    return score, sig


def make_id(rec):
    key = '%s|%s' % (rec.get('session', ''), (rec.get('text') or '')[:300])
    return hashlib.sha1(key.encode('utf-8', 'ignore')).hexdigest()[:12]


def append_inbox(rec):
    """Store one signal: secrets redacted first, in a 0600 file inside 0700 folders; expired records go first."""
    rec = redact_record(rec)
    private_dir(LEARN)
    private_dir(INBOX)
    purge_expired()
    rec.setdefault('ts', time.strftime('%Y-%m-%dT%H:%M:%S'))
    rec.setdefault('id', make_id(rec))
    with private_open(os.path.join(INBOX, time.strftime('%Y-%m') + '.jsonl')) as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + '\n')
    return rec['id']


def inbox_records():
    out = []
    if not os.path.isdir(INBOX):
        return out
    for fn in sorted(os.listdir(INBOX)):
        if not fn.endswith('.jsonl'):
            continue
        try:
            with open(os.path.join(INBOX, fn), encoding='utf-8', errors='replace') as fh:
                for line in fh:
                    line = line.strip()
                    if line:
                        try:
                            out.append(json.loads(line))
                        except ValueError:
                            pass
        except OSError:
            pass
    return out


def load_state():
    try:
        with open(STATE_FILE, encoding='utf-8') as fh:
            return json.load(fh)
    except Exception:
        return {}


def save_state(state):
    private_dir(LEARN)
    tmp = STATE_FILE + '.tmp'
    with private_open(tmp, 'w') as fh:
        json.dump(state, fh, indent=1)
    os.replace(tmp, STATE_FILE)


def learning_backlog():
    """(number of unreviewed inbox records, timestamp of the last review or None)."""
    st = load_state()
    done = set(st.get('processed_ids') or [])
    ids = set(r.get('id') for r in inbox_records() if r.get('id') and r.get('id') not in done)
    return len(ids), st.get('last_review_ts')


def repo_root(start):
    if not start:
        return None
    p = os.path.abspath(os.path.expanduser(start))
    while True:
        if os.path.exists(os.path.join(p, '.git')):
            return p
        parent = os.path.dirname(p)
        if parent == p:
            return None
        p = parent


def in_icloud(path):
    if sys.platform != 'darwin' or not config().get('icloud_warning', True):
        return False
    p = os.path.abspath(path)
    return any(p == r or p.startswith(r + os.sep) for r in ICLOUD_ROOTS)


# Codex user turns the user did not type: automation heartbeats, delegations from another agent, question replies
CODEX_NOT_TYPED = re.compile(r'^\s*<(heartbeat|codex_delegation|send_user_message_question_reply)\b')
CODEX_BROWSER = re.compile(r'(?s)^\s*<in-app-browser-context\b.*?</in-app-browser-context>\s*')
CODEX_REQUEST = '## My request for Codex:'
CODEX_AGENT_CLIENTS = ('Claude Code',)  # app-server clients that send another agent's prompts (codex-plugin-cc)


def codex_meta(path):
    """session_meta of a rollout (its first line), or None when it cannot be read."""
    try:
        if path.endswith('.zst'):
            with subprocess.Popen(['zstd', '-dcq', path], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
                first = proc.stdout.readline()
                proc.kill()
        else:
            with open(path, 'rb') as fh:
                first = fh.readline()
        ev = json.loads(first)
    except (OSError, ValueError):
        return None
    return ev.get('payload') if ev.get('type') == 'session_meta' else None


def codex_typed(meta):
    """Only sessions the user drove: not subagent or guardian threads (their user turns come from the parent agent),
    not codex exec or MCP runs (scripted prompts), not the Claude plugin's app-server threads."""
    src = meta.get('source')
    return not (meta.get('parent_thread_id') or isinstance(src, dict) or src in ('exec', 'mcp')
                or meta.get('thread_source') not in (None, 'user') or meta.get('originator') in CODEX_AGENT_CLIENTS)


def codex_user_text(text):
    if CODEX_NOT_TYPED.match(text):
        return ''
    text = CODEX_BROWSER.sub('', text)
    if CODEX_REQUEST in text:
        text = text.split(CODEX_REQUEST, 1)[1]
    return text.strip()
