#!/usr/bin/env bash
# agent-core-kit installer for Claude Code and Codex: one rulebook, subagents, hooks and skills for both.
#
#   bash install.sh                    first install; when the kit is already installed, the same as --sync
#   bash install.sh --sync [--archive-removed]
#                                      rebuild and copy rules, subagents, skills and hooks; refresh git pre-commit hooks.
#                                      --archive-removed confirms moving agents and skills the kit no longer ships into
#                                      the backup; without it they stay, and --check reports them
#   bash install.sh --check            show drift between this kit (plus your local/ folder) and what is installed
#   bash install.sh --update <tag|commit> [--confirm <commit>]
#                                      fetch, refuse a branch, show the diff of every managed file, and only after you
#                                      confirm that exact commit check it out and sync it (bin/update.py)
#   bash install.sh --rollback         go back to the kit version installed before the last --update
#   bash install.sh --restore <name>   put a backup from local/backups/ back
#   bash install.sh --uninstall        take the kit out of both tools and put back what the install changed (your own
#                                      CLAUDE.md, settings values, ...); the kit's files move into a backup, nothing is deleted
#   bash install.sh --clean-slate      first install that also moves your existing ~/.claude agents, skills, commands,
#                                      rules and hooks into the backup (default: they stay and the kit installs beside them)
#
# Environment: AGENT_CORE_LOCAL moves the local/ folder (install.sh records it in ~/.claude/hooks/agent-core/.local-dir, so
# later runs and the hooks find it without the variable); AGENT_CORE_CODEX_RUNNING=0 skips the "is Codex running" check.
set -euo pipefail

CORE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLAUDE_DIR="$HOME/.claude"
CODEX_DIR="$HOME/.codex"
# The personal folder: AGENT_CORE_LOCAL, else the one recorded at install (.local-dir), else <kit>/local.
RECORDED_LOCAL=""
if [ -f "$CLAUDE_DIR/hooks/agent-core/.local-dir" ]; then
  RECORDED_LOCAL="$(cat "$CLAUDE_DIR/hooks/agent-core/.local-dir" 2>/dev/null || true)"
fi
LOCAL="${AGENT_CORE_LOCAL:-}"
if [ -z "$LOCAL" ] && [ -n "$RECORDED_LOCAL" ]; then
  LOCAL="$RECORDED_LOCAL"
  # <old kit>/local that is gone because the kit folder moved: the personal folder moved with it
  OLD_CORE="$(cat "$CLAUDE_DIR/hooks/agent-core/.core-dir" 2>/dev/null || true)"
  if [ -n "$OLD_CORE" ] && [ "$OLD_CORE" != "$CORE" ] && [ "$LOCAL" = "$OLD_CORE/local" ] && [ ! -d "$LOCAL" ]; then
    LOCAL="$CORE/local"
  fi
fi
[ -n "$LOCAL" ] || LOCAL="$CORE/local"
case "$LOCAL" in "~" | "~/"*) LOCAL="$HOME${LOCAL#\~}" ;; esac
case "$LOCAL" in /*) ;; *) LOCAL="$PWD/$LOCAL" ;; esac
export AGENT_CORE_DIR="$CORE"
export AGENT_CORE_LOCAL="$LOCAL"
PY=""
BK=""
JOURNAL=""
CODEX_WAITS=""

tilde() {
  local rest
  case "$1" in
    "$HOME") echo "~" ;;
    "$HOME"/*) rest="${1#$HOME}"; echo "~$rest" ;;
    *) echo "$1" ;;
  esac
}
KIT_T="$(tilde "$CORE")"

die() { echo "agent-core: $*" >&2; exit 1; }
warn() { echo "warning: $*" >&2; }

usage() {
  sed -n '2,21p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

preflight() {
  case "$(uname -s 2>/dev/null || echo unknown)" in
    MINGW* | MSYS* | CYGWIN*) die "Windows is not supported. Use WSL, or macOS or Linux." ;;
  esac
  PY="$(command -v python3 || true)"
  [ -n "$PY" ] || die "python3 not found. On macOS run: xcode-select --install, then rerun this script."
  "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' ||
    die "python3 3.9 or newer is needed (found $("$PY" -c 'import sys; print("%d.%d" % sys.version_info[:2])')). On macOS run: xcode-select --install"
  command -v git >/dev/null 2>&1 || die "git not found. On macOS run: xcode-select --install, then rerun this script."
  if [ "${1:-}" != "quiet" ]; then
    command -v claude >/dev/null 2>&1 ||
      warn "claude CLI not found; the Codex plugin for Claude Code is skipped. Install Claude Code, then rerun: bash $KIT_T/install.sh --sync"
    if ! command -v codex >/dev/null 2>&1 && [ ! -d "$CODEX_DIR" ]; then
      warn "codex CLI not found and $(tilde "$CODEX_DIR") does not exist; Codex files are skipped. Install and start Codex once, then rerun: bash $KIT_T/install.sh --sync"
    fi
  fi
}

build() { "$PY" "$CORE/bin/build.py" "$@" || die "bin/build.py $* failed (see above). Backups, if any: $(tilde "$LOCAL/backups")"; }

is_installed() { [ -f "$CLAUDE_DIR/hooks/agent-core/guard.py" ] && [ -f "$CLAUDE_DIR/hooks/agent-core/.core-dir" ]; }

git_identity() {
  # local/ commits need a name and email; borrow neutral ones only when git has none configured.
  if [ -z "$(git -C "$LOCAL" config user.name 2>/dev/null || true)" ]; then
    export GIT_AUTHOR_NAME="agent-core" GIT_COMMITTER_NAME="agent-core"
  fi
  if [ -z "$(git -C "$LOCAL" config user.email 2>/dev/null || true)" ]; then
    export GIT_AUTHOR_EMAIL="agent-core@localhost" GIT_COMMITTER_EMAIL="agent-core@localhost"
  fi
}

# Paths in local/ that must never reach its commits: backups can hold copies of settings.json (which may contain
# tokens), and the learning data holds captured session text.
LOCAL_IGNORED=("backups/" "install-state.json" "versions.json" "learning/inbox/" "learning/review/" "learning/.state.json"
  "learning/.notice_state.json" "learning/hook-errors.log" "learning/codex-scratch-runs.log" ".DS_Store" "__pycache__/")

reconcile_gitignore() {
  # A new local/.gitignore gets the whole list; an existing one (an earlier kit's, or edited by you) gets each missing
  # pattern appended once, after your own lines.
  local f="$LOCAL/.gitignore" p added=0
  if [ ! -f "$f" ]; then
    printf '%s\n' "# backups can hold copies of settings.json, which may contain tokens" "${LOCAL_IGNORED[@]}" >"$f"
    return
  fi
  for p in "${LOCAL_IGNORED[@]}"; do
    grep -qxF -- "$p" "$f" && continue
    if [ "$added" -eq 0 ]; then
      [ -z "$(tail -c1 "$f")" ] || printf '\n' >>"$f"
      printf '%s\n' "# added by agent-core-kit: sensitive paths that stay out of local/'s commits" >>"$f"
    fi
    printf '%s\n' "$p" >>"$f"
    added=$((added + 1))
  done
  [ "$added" -eq 0 ] || echo "       $(tilde "$f"): added $added sensitive path(s) that were not ignored yet"
}

ensure_local() {
  local d
  mkdir -p "$LOCAL/learning"
  for d in inbox review proposals; do
    mkdir -p "$LOCAL/learning/$d"
  done
  if [ ! -f "$LOCAL/AGENTS.md" ]; then
    cp "$CORE/templates/core/AGENTS.md" "$LOCAL/AGENTS.md"
    chmod u+rw "$LOCAL/AGENTS.md"
    echo "       created $(tilde "$LOCAL")/AGENTS.md (your rulebook; /setup rewrites it)"
  fi
  if [ ! -f "$LOCAL/config.json" ]; then
    cp "$CORE/config.example.json" "$LOCAL/config.json"
    chmod u+rw "$LOCAL/config.json"
    echo "       created $(tilde "$LOCAL")/config.json"
  fi
  reconcile_gitignore
  if [ ! -d "$LOCAL/.git" ]; then
    for d in inbox review proposals; do
      [ -e "$LOCAL/learning/$d/.gitkeep" ] || : >"$LOCAL/learning/$d/.gitkeep"
    done
    git_identity
    git -C "$LOCAL" init -q
    git -C "$LOCAL" symbolic-ref HEAD refs/heads/main >/dev/null 2>&1 || true
    git -C "$LOCAL" add -- AGENTS.md config.json .gitignore learning
    git -C "$LOCAL" -c commit.gpgsign=false commit -q -m "agent-core-kit: initial local files" >/dev/null ||
      warn "could not commit in $(tilde "$LOCAL"); run git there yourself"
    echo "       $(tilde "$LOCAL") is now a git repo with those files committed"
  fi
}

snapshot() {
  # first install: copy every file the kit may change into the backup before anything is touched (a symlink is saved
  # by content and noted as a link)
  build --snapshot
}

copy_managed() {
  build --install-claude
  build --install-skills
  build --install-codex
  build --install-plugin
}

git_hooks() {
  if [ "$1" = install ]; then
    "$PY" "$CORE/bin/git_hooks.py" install -q || die "the git pre-commit hook could not be installed (see above)"
  else
    "$PY" "$CORE/bin/git_hooks.py" "$1" -q || true
  fi
}

new_backup_dir() {
  BK="$LOCAL/backups/$(date +%Y%m%d-%H%M%S)${AGENT_CORE_BACKUP_SUFFIX:-}"
  export AGENT_CORE_BACKUP="$BK"
}

# The install is one transaction. Everything is validated and built before the first change; from begin_transaction
# on, every file the kit changes is journaled (AGENT_CORE_JOURNAL), and any failure (a failed step, a missing
# control at the final check) puts all of it back and exits non-zero. Only a passing final check reports success.
begin_transaction() {
  mkdir -p "$LOCAL/backups"
  JOURNAL="$(mktemp -d "$LOCAL/backups/.journal-XXXXXX")" || die "could not create the install journal; nothing was changed"
  export AGENT_CORE_JOURNAL="$JOURNAL"
  trap 'abort_transaction $?' EXIT
}

abort_transaction() {
  local rc="$1"
  trap - EXIT
  if [ -n "$JOURNAL" ]; then
    [ "$rc" -ne 0 ] || rc=1
    echo "agent-core: the install did not finish, so everything it changed is being put back" >&2
    if "$PY" "$CORE/bin/build.py" --rollback "$JOURNAL"; then
      echo "agent-core: rolled back; your setup is as it was before this run. Nothing was installed." >&2
    else
      echo "agent-core: the rollback could not put everything back (see above). Backups: $(tilde "$LOCAL/backups")" >&2
    fi
  fi
  exit "$rc"
}

commit_transaction() {
  trap - EXIT
  "$PY" "$CORE/bin/build.py" --commit "$JOURNAL" >/dev/null 2>&1 || true
  JOURNAL=""
  unset AGENT_CORE_JOURNAL
}

final_check() {
  local rc=0
  "$PY" "$CORE/bin/build.py" --check --after-install || rc=$?
  case "$rc" in
    0) CODEX_WAITS="" ;;
    3) CODEX_WAITS=1 ;;
    *) die "the final check found installed controls missing (see above)" ;;
  esac
}

first_install() {
  local clean="${1:-}"
  new_backup_dir
  "$PY" "$CORE/bin/build.py" --validate || die "nothing was changed"
  echo "1/7  Setting up your local folder ($(tilde "$LOCAL"))"
  ensure_local
  echo "2/7  Checking your settings and building"
  "$PY" "$CORE/bin/build.py" --validate || die "nothing was installed"
  build
  echo "3/7  Backing up the files the kit will change"
  begin_transaction
  snapshot
  if [ "$clean" = "clean" ]; then
    echo "4/7  Moving your existing ~/.claude agents, skills, commands, rules and hooks into the backup (--clean-slate)"
    build --clean-slate
  else
    echo "4/7  Leaving your existing agents, skills, commands, rules and hooks where they are"
  fi
  echo "5/7  Installing instructions, subagents, hooks and skills"
  copy_managed
  echo "6/7  Merging settings and installing the git pre-commit hook"
  if [ "$clean" = "clean" ]; then
    build --merge-settings clean
  else
    build --merge-settings fresh
  fi
  git_hooks install
  echo "7/7  Checking"
  final_check
  commit_transaction
  if [ -n "$CODEX_WAITS" ]; then
    printf '\nInstalled for Claude Code. The Codex files above wait until no Codex process runs: quit Codex, then run: bash %s/install.sh --sync\n' "$KIT_T"
  else
    printf '\nInstalled.\n'
  fi
  cat <<MSG

Next:
  1. Start a new Claude Code session so the hooks and subagents load.
  2. Run /setup. It asks a few questions and writes your rules and config into $(tilde "$LOCAL").
  3. Codex: run codex, type /hooks, and trust the new hooks once.

Update later:   bash $KIT_T/install.sh --update <release tag or commit>   (shows the diff; you confirm the commit)
Check drift:    bash $KIT_T/install.sh --check
MSG
  if [ -d "$BK" ]; then
    echo "Backup of what was replaced: $(tilde "$BK")"
    echo "Put it back:    bash $KIT_T/install.sh --restore $(basename "$BK")"
    if [ -f "$BK/claude/CLAUDE.md" ] || [ -f "$BK/codex/AGENTS.md" ]; then
      echo "Your old CLAUDE.md or AGENTS.md is no longer loaded; copy anything you want to keep into"
      echo "$(tilde "$LOCAL")/AGENTS.md (or claude.md / codex.md there), or run /setup."
    fi
  fi
  echo "Remove the kit again: bash $KIT_T/install.sh --uninstall (puts your own files back; the kit's files move into a backup)"
}

sync_install() {
  local old=""
  new_backup_dir
  "$PY" "$CORE/bin/build.py" --validate || die "nothing was changed"
  if [ -f "$CLAUDE_DIR/hooks/agent-core/.core-dir" ]; then
    old="$(cat "$CLAUDE_DIR/hooks/agent-core/.core-dir" 2>/dev/null || true)"
    if [ -n "$old" ] && [ "$old" != "$CORE" ]; then
      echo "note: the installed hooks pointed at $old; they now point at $CORE"
    fi
  fi
  if [ -n "$RECORDED_LOCAL" ] && [ "$RECORDED_LOCAL" != "$LOCAL" ]; then
    echo "note: the installed hooks pointed at the personal folder $RECORDED_LOCAL; they now point at $LOCAL"
  fi
  ensure_local
  "$PY" "$CORE/bin/build.py" --validate || die "nothing was changed"
  build
  begin_transaction
  copy_managed
  build --merge-settings keep
  git_hooks install
  final_check
  commit_transaction
  if [ -d "$BK" ]; then
    echo "Backup of what was replaced: $(tilde "$BK") (restore: bash $KIT_T/install.sh --restore $(basename "$BK"))"
  fi
  if [ -n "$CODEX_WAITS" ]; then
    echo "Synced for Claude Code. The Codex files above wait until no Codex process runs: quit Codex, then run: bash $KIT_T/install.sh --sync"
  else
    echo "Synced. Changes to hooks, subagents and instructions apply from the next session."
  fi
}

check_install() {
  local rc=0
  is_installed || die "the kit is not installed here yet. Run: bash $KIT_T/install.sh"
  "$PY" "$CORE/bin/build.py" --check || rc=$?
  "$PY" "$CORE/bin/git_hooks.py" check -q || rc=$?
  return "$rc"
}

restore() {
  local name="${1:-}"
  if [ -z "$name" ]; then
    die "usage: install.sh --restore <name>. Available: $(ls "$LOCAL/backups" 2>/dev/null | tr '\n' ' ')"
  fi
  case "$name" in */* | .*) die "give the backup's name (a folder in $(tilde "$LOCAL/backups")), not a path" ;; esac
  "$PY" "$CORE/bin/build.py" --restore "$name"
}

uninstall_all() {
  git_hooks uninstall
  build --uninstall
}

case "${1:-}" in
  "")
    preflight
    if is_installed; then
      echo "agent-core-kit is already installed; running --sync (use --restore to go back)."
      sync_install
    else
      first_install
    fi
    ;;
  --sync)
    case "${2:-}" in
      "") ;;
      --archive-removed) export AGENT_CORE_ARCHIVE_REMOVED=1 ;;
      *) die "unknown option $2 for --sync (use --archive-removed)" ;;
    esac
    preflight
    if is_installed; then sync_install; else first_install; fi
    ;;
  --clean-slate)
    preflight
    if is_installed; then
      die "agent-core-kit is already installed, and --clean-slate is for a first install only. To move more of your own files aside, run bash $KIT_T/install.sh --uninstall first, then --clean-slate again."
    fi
    first_install clean
    ;;
  --check)
    preflight quiet
    check_install
    ;;
  --update)
    preflight quiet
    is_installed || die "the kit is not installed here yet. Run: bash $KIT_T/install.sh"
    shift
    exec "$PY" "$CORE/bin/update.py" update "$@"
    ;;
  --rollback)
    preflight quiet
    exec "$PY" "$CORE/bin/update.py" rollback
    ;;
  --restore)
    preflight quiet
    restore "${2:-}"
    ;;
  --uninstall)
    preflight quiet
    uninstall_all
    ;;
  -h | --help)
    usage
    ;;
  *)
    die "unknown option $1 (use --sync, --check, --update <tag|commit>, --rollback, --restore <name>, --uninstall or --clean-slate)"
    ;;
esac
