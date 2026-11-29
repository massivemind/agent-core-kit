# agent-core-kit

One rulebook, one set of guards, one learning loop, shared by Claude Code and Codex. Claude orchestrates and does the judgment work. Codex gives a second opinion, reviews PRs next to Claude, and takes overflow work when your Claude week runs low. Your personal rules and settings live in `local/`, which updates never touch.

## Short version

- A rulebook (`local/AGENTS.md`) that both tools load, plus a small adapter per tool.
- Subagents with model routing: Opus orchestrates, Sonnet carries the volume, Opus reviews, a gated top-tier advisor for hard calls.
- Hooks in both tools that deny destructive commands and name the safe alternative.
- A learning loop: corrections are captured, a curator proposes rules, you approve, a script applies them.
- A PR gate: independent Claude and Codex reviews of the exact head, with an optional provider-outage fallback requiring one passing review and passing full tests.
- Skills for handoffs, fan-out, worktrees, lean instruction files and verification.

Install:

```
git clone <repo-url> ~/agent-core-kit
cd ~/agent-core-kit
git checkout <release tag>      # or a commit you have read; never run an unchecked moving main
bash install.sh
claude
/setup
```

`/setup` is a short interview that writes your rulebook and config, syncs both tools and checks the result. Then run `/hooks` once inside Codex and trust the kit's hooks.

## Requirements

- macOS or Linux. Windows is not supported.
- Python 3.9 or newer, standard library only.
- git.
- The Claude Code CLI (v2.1.251 or later, so each subagent's own model wins over the Sonnet default) and the Codex CLI (0.163 or later: the hook payloads `claude/hooks/codex_hook.py` reads were checked on codex-cli 0.163, and a later CLI that changes them needs a kit update), both signed in. These are the supported versions; the kit's own CI (`.github/workflows/ci.yml`) runs the whole suite on Python 3.9 and 3.13 on every push and pull request, with a read-only token, actions pinned to full commit SHAs and a timeout on every job.
- `gh`, signed in, for the PR gate and `pr_review.py`.
- Node.js, for OpenAI's Codex plugin for Claude Code (`/codex:review`, `pr_review.py <pr> codex`).
- Optional: `zstd`, so the learning loop can read Codex's compressed sessions (`brew install zstd`).

## Install and /setup

Clone the repo anywhere. `~/agent-core-kit` is the suggested spot, and the examples below use it.

1. `bash install.sh` checks your settings files before it changes anything (valid JSON, and every nested shape it merges: `permissions`, its rule lists, `hooks`, `env`, `autoMode`, and the Codex `hooks.json`), creates `local/` (your own git repo) from the templates, builds, backs up the files it replaces into `local/backups/<timestamp>/`, installs, and merges settings. The install is one transaction: every file it changes is journaled first, and if any step fails (a plugin command, the git pre-commit hook, a merge) or the final check finds a control missing, it puts everything back and exits non-zero. A file that is already as it was is left untouched (so a read-only folder whose files never changed rolls back cleanly), and the rollback says how many changes it undid and how many were already in place. It prints `Installed.` only after that check passes; when Codex is open, it says the Codex files wait instead. Your existing agents, skills, commands, hooks, model and env settings stay where they are; the kit installs next to them, and a same-named agent or skill of yours is left alone with a message. `local/install-state.json` records what install changed, so uninstall can put it back. Add `--clean-slate` if you want the old ones archived first.
2. Start a new Claude Code session so hooks and subagents load, then run `/setup`. It reads your previous global instructions, asks about you, how much autonomy agents get, your projects folder and data you want protected, writes `local/AGENTS.md` and `local/config.json`, runs `install.sh --sync` and `--check`, and ends with a numbered list of anything only you can do.
3. In Codex, run `/hooks` and trust the kit's hooks. Codex runs hooks only after you review them.
4. Run `gh auth login` if `gh` is not signed in yet.

Rerun `/setup` any time to change answers.

## What gets installed where

| From the kit | Installed to |
|---|---|
| `local/AGENTS.md` + `adapters/claude.md` + `local/claude.md` | `~/.claude/CLAUDE.md` (generated, do not edit) |
| `local/AGENTS.md` + `adapters/codex.md` + `local/codex.md` | `~/.codex/AGENTS.md` (generated, do not edit) |
| `claude/agents/*.md` | `~/.claude/agents/` |
| The same roles for Codex (`explorer`, `worker`, `verifier`, `reviewer`) | `~/.codex/agents/*.toml` |
| `skills/*` | `~/.claude/skills/` and `~/.agents/skills/` (Codex reads that one) |
| `claude/hooks/*.py` | `~/.claude/hooks/agent-core/`, with `.core-dir` and `.local-dir` naming the kit and your `local/` |
| `claude/settings.json` | merged into `~/.claude/settings.json`; your own rules and settings are kept |
| Codex hooks and rules | `~/.codex/hooks.json`, `~/.codex/rules/` |
| `vendor/codex-plugin-cc` | Claude Code plugin `codex@openai-codex` |
| A pre-commit hook | every git repo under `projects_root` (off when it is empty) |
| What the installer replaced | `local/backups/<timestamp>/` |

Skills and agents are tracked in manifests. The installer adds or replaces only its own files and leaves anything of yours with the same name alone, with a message. An agent or skill the kit stops shipping is not left silently active: `--sync` names it and `--check` reports it as drift until you confirm with `bash install.sh --sync --archive-removed`, which moves it into that run's backup (`--restore` brings it back). A manifest entry that is not a plain file or folder name (a path with `/` or `..`) is refused and named, so neither archiving nor `--uninstall` reaches outside the folder through it. If `~/.claude/CLAUDE.md` or another file it writes is a symlink (dotfiles), the link stays and the content goes through it.

The pre-commit hook is skipped, with a message, in repos whose hooks come from the pre-commit framework, husky or lefthook. A hook of your own is chained only when you run `install.sh`, never silently at session start.

## Daily use

| You want | Run |
|---|---|
| Log a lesson now | `/learn <what went wrong> -> <rule>` |
| Turn captured corrections into proposed rules | `/learn review` |
| Remove rules that stopped earning their place (monthly) | `/learn prune` |
| Check the learning loop | `/learn status` |
| Create or slim a repo's AGENTS.md, CLAUDE.md and rules | `/instructions` |
| Hand work to another session or tool | `/handoff` |
| Split work across subagents | `/fanout` |
| Create, list or retire a worktree safely | `/worktree` |
| Get a read-only Claude review of a Codex diff | the `claude-review` skill, in Codex |
| Review a PR, including provider outages | `python3 ~/agent-core-kit/bin/pr_review.py <pr> auto` (`claude`, `codex`, and `codex --adversarial` remain available) |
| See plan usage and where new lanes should go | `python3 ~/agent-core-kit/bin/usage.py` |
| Redo the first-run interview | `/setup` |
| Compare what is installed with the kit | `bash ~/agent-core-kit/install.sh --check` |

Some skills load on their own when the task matches: `explain-codebase`, `verify-deployment`, `verify-final-artifacts`, `verify-native-controls`, `recover-background-work` and `audit-data-sources`.

## Scripts in bin/

| Script | What it does |
|---|---|
| `trash.py` | Moves files into a dated `_to_delete/` with a manifest; `--restore` puts one back. Nothing here deletes. |
| `secret.sh` | Stores and reads tokens as `agent/<provider>/<account>` in the macOS keychain, or the desktop secret store on Linux. Values never pass through argv. |
| `lint.py` | Checks instruction files against their line budgets and flags log sections, stale paths and shouting. |
| `learn.py`, `apply.py` | The learning loop: capture, mine, bundle, and apply approved proposals. |
| `usage.py` | Claude and Codex plan usage in under 10 seconds, plus the routing call. A number it cannot read is reported as unknown, never guessed. |
| `pr_review.py`, `claude-review.sh` | The two PR reviews and the read-only Claude review. |
| `lane.sh` | Marks a worktree as one tool's lane. |
| `codex_scratch.py` | A throwaway Codex home for tests. It copies no credential file (sign the scratch home in on its own with `CODEX_HOME=<dir>/codex-home codex login`) and passes only an allowlist of environment variables, listed in its header: no tokens, keys or agent sockets. Scratch runs count against your Codex plan. |
| `update.py` | What `install.sh --update` and `--rollback` run: a verified update to a release tag or confirmed commit, and going back. |
| `build.py`, `git_hooks.py`, `precommit.py` | What `install.sh` drives: builds, installs, checks, and the instruction-file pre-commit hook. |

## Model routing

| Role | Model | Effort | Job |
|---|---|---|---|
| Main session | Opus | medium | Plans, delegates, judges. `/effort high` for planning, hard debugging and merging parallel work. |
| `Explore` | Sonnet | medium | Read-only search and summaries. |
| `worker` | Sonnet | high | One scoped implementation with tests. |
| `verifier` | Sonnet | medium | Runs the repo's gates and checks the real boundary. Returns PASS, FAIL or UNVERIFIED. |
| `researcher` | Sonnet | medium | Web and docs research with sources and confidence. |
| `reviewer` | Opus | high | Read-only, defect-first review of a diff. |
| `curator` | Opus | high | Turns captured lessons into proposed rules. |
| `advisor` | Fable | high | Second opinion on a high-stakes call, or after a task failed its checks twice at Opus high. Gated: Claude Code asks you before it starts. |
| Haiku | Haiku | n/a | Trivial mechanical work only, after a script could not do it. Never a judgment call. |
| Codex `explorer`, `worker`, `verifier`, `reviewer` | Codex's default model | its default | Codex's own subagents. Pin a model per role with `codex.models` in the config. |

Subagents without a pinned model run on Sonnet. When a model refuses or a task keeps failing, the agent names the next tier to try (advisor, then Opus, then Sonnet) and never Haiku.

## How Claude and Codex split the work

- **Claude orchestrates.** Planning, delegation, judgment calls and work you steer stay in Claude Code.
- **Codex is the second opinion and the overflow lane.** New implementation lanes go to Claude until `bin/usage.py` reports Claude's weekly usage past `routing.claude_week_limit_pct` (80 by default). Past that, new lanes go to Codex. If both are past it, running lanes finish and no new ones start.
- **The review gate covers deploy branches.** `pr_review.py <pr> auto` attempts both providers on the exact PR head. Both must pass when available. If `pr_gate.allow_single_on_unavailable` is enabled, a confirmed quota, authentication, service or missing-CLI outage may use one real PASS plus a passing configured full test suite. Claude runs with `--output-format json`: typed API status fields classify quota, authentication and service outages. A bad model or request, a budget or turn limit, and a completed result hold the gate. For older Claude CLIs and CLI-built errors without an API status, only a short diagnostic (at most 500 characters) may establish an outage; a long partial review cannot. Codex requires typed provider error codes. A missing CLI is checked independently. A BLOCK always holds the merge. Both unavailable, malformed results, timeouts, failed tests or stale evidence hold it too. Only your signed-in gh user or `pr_gate.reviewers` may publish counted evidence; only `pr_review.py` posts it. A new commit needs fresh reviews and tests. Codex bot reviews cannot supply the outage fallback. Once an automatic run starts, its latest completed result controls the gate. Failed or interrupted automatic runs require a fresh successful `auto` run; manual verdict comments cannot reuse an older automatic success.

Invoke the installed review runner from the PR checkout. Fallback tests run offline in a disposable
Docker container. Build the worker once from a trusted checkout: `docker build -t agent-core-review-tests:1 tools/review-tests`. Keep the local Docker engine
running when using fallback. The worker receives a shallow snapshot of the reviewed commit, without the
reviewer's files, environment or credentials. If it cannot run the configured full suite, the merge stays held.
Verify the worker with `python3 tools/review-tests/probe.py`.

- **Claude reviews Codex's own diffs.** Codex runs the `claude-review` skill, which starts a read-only Claude Opus session. The wrapper supplies the committed diff on stdin and disables all tools, so the reviewer cannot open host files or run Git commands. A configured provider outage uses the same review gate fallback. Set `AGENT_CORE_CLAUDE_REVIEW_MODEL=fable` to use the next reviewer tier; the default is `opus`, and other values are refused before Claude runs.
- **Lanes.** A lane is a worktree one tool works in. `bin/lane.sh <worktree> <claude|codex>` writes `.agent-lane` there, and the other tool's guard refuses commits in it. Work crosses over through a note from `/handoff`.
- **The Codex plugin.** OpenAI's plugin adds `/codex:review`, `/codex:adversarial-review`, `/codex:rescue`, `/codex:status`, `/codex:result` and `/codex:cancel` to Claude Code. Rescue is read-only unless you pass `--write`, and the stop-time review gate stays off.

Codex reviews block on any P0 or P1 finding. The adversarial review blocks on a needs-attention verdict.

The automatic runner records the unavailable provider separately from a verdict, runs the configured test command,
and posts the actual exit code and positive test count. It checks clean source and the local and remote heads before
publishing. The gate checks the author, exact head, base branch, base commit and configured command. A change to the
base branch's tip aborts an in-flight automatic run and invalidates its completed result, even if the PR head is
unchanged. Run `auto` again against the current base. Supported test summaries are
unittest, pytest and Jest/Vitest; no positive test count means no passing evidence. Existing personal configs stay
unchanged during updates; use `/setup` or edit `local/config.json` to opt in and configure test commands.

Fallback test commands must work offline without embedded credentials. Credential-like assignments and key,
token, secret or password options are rejected before publication. Receipts preserve the exact configured argv;
the runner validates structured data separately from redacting review prose.

```text
PR head -> Claude + Codex reviews -> both PASS -> merge
                                -> one unavailable + one PASS -> full tests -> merge, if enabled
                                -> BLOCK / both unavailable / tests fail -> hold
```

## The guard hook

A PreToolUse hook parses every shell command (quotes, pipes, `bash -c`, heredocs, `sudo` and `env` wrappers) and denies the dangerous ones, including commands hidden in `eval`, `$( )`, backticks, pipes into `sh` and heredocs fed to a shell. Each denial names the alternative. It asks only for gated models; everything else is a plain deny, so bypass mode does not stall on it. The same policy runs in Codex through its hooks, with a rules file as a second layer for unconditional Git denials. The hook checks complete staging paths and permits named staging such as `git add -A src/file.py`.

| Blocked | Use instead |
|---|---|
| `git add -A`, `git add .`, `git add ..`, `git stage`, `:(top)` pathspecs, `git commit -a` | Stage files by name. |
| Force-push to main or master (including a lease push with no refspec while on main), deleting main, `git update-ref -d` | Push a branch and open a PR. |
| Plain `git push --force`, `--mirror`, remote branch deletes | `--force-with-lease` on your own branch; push branches by name; leave remote branches alone. |
| `git reset --hard`, discarding all changes (`checkout .`, `restore .`, `switch -f`, `--discard-changes`) | `git stash push -u` first, then `git reset --keep <ref>`. |
| `git clean`, `git branch -D`, dropping stashes, history rewrites | Move untracked files to `_to_delete/`; `git branch -d`; leave stashes; add a new commit. |
| `git worktree remove` or a real `prune`, `mv` on a worktree | The `worktree` skill: `git worktree move` into `_archive/`. |
| `rm -r` outside build folders and temp | `bin/trash.py <paths>`: dated `_to_delete/`, a manifest, `--restore`. A lone `rm -r` of plain literal paths is rewritten to it; anything with shell syntax in it is denied instead. |
| `find -delete`, `find -exec rm`, bulk or pattern moves out of a repo | List the matches, show them to the user, then `bin/trash.py --approved`. |
| `DROP`, `TRUNCATE`, `ALTER ... DROP COLUMN` in SQL clients, heredocs and SQL MCP tools (every string of the tool's input, nested fields included, and all of them joined, with and without a space) | Rename to `_to_delete_<date>_<name>`. |
| Reading `.env` files (cat, grep, rg, awk, sed, source, cp, globs like `.env*`) | Read `.env.example` or check variable names. |
| Writes, deletes and moves in `protected_dirs` by the shell writers the guard knows (below), or of a parent of a protected path entry | Prove the change on a scratch copy; the user decides. |
| Schema changes to a `protected_supabase` project outside `scripts/deploy` | Use the repo's deploy script. |
| Applying learning proposals directly | Leave them for the user and say how many wait. |
| Spawning a subagent on a model in `gated_models`, whether the call names it or the agent's definition selects it | Not denied: Claude Code asks you first. |
| `gh pr merge` without required reviews or outage/test evidence, merging through `gh api` | Run `pr_review.py <pr> auto`, read its results, then `gh pr merge`. |
| Committing in a worktree whose `.agent-lane` names the other tool | Leave the change uncommitted and write a handoff note. |

Every rule of the shell guard reads a redirection wherever it stands, in front of the command word too, also glued to a list, pipe or subshell operator with no space between them and with bash's named descriptor (`{name}`) in place of a number: `2>/dev/null git reset --hard` is judged as `git reset --hard 2>/dev/null`, and a redirection is never taken for an operand such as the destination of `cp`, while a word whose value only looks like one (a variable holding `<`) is an operand there, as bash reads it. For `protected_dirs` the shell guard checks the target of the writers it knows: redirects, `tee`, `touch`, `truncate`, `chmod`, `chown`, `shred`, `unlink`, `rmdir`, `mkdir`, `rm`, `mv`, `cp`, `rsync` (its destination, which a `--delete` option prunes like `rm -r`, the sources `--remove-source-files` deletes, `--backup-dir`, `--partial-dir`, `--temp-dir`, `--log-file` and the batch files), `ditto`, `install` (`-d` makes every operand a folder), `ln` (the folder of `-t` or `--target-directory` in every spelling, and the current folder for a single operand), `scp` to a local destination, `sed` (also as `gsed`) and `perl` in place in every spelling (`-i[SUFFIX]`, `--in-place[=SUFFIX]` or a prefix of it, inside a cluster such as `-Ei`, `-ni`, `-0pi`, after the operands; sed's options wherever they stand, so an input file before `-e` or `-f` is read as an input file, and perl's `-I`, `-M` and `-m` with their value in the next word), `sqlite3`/`duckdb` on a database file, `dd of=`, the patch appliers (`apply_patch`/`applypatch` as Codex's shell tool runs them, `codex --codex-run-as-apply-patch`, `patch`, `git apply`: every file the patch or diff names, a C-quoted name as `git diff` writes a non-ASCII one decoded, at the `-p` depth given, `-p1` for `git apply` without one and the base name for `patch` without one, under `-d`/`--directory`), `tar` (the archive it writes, the files `--remove-files` deletes, and on extraction the folder of `-C` and `--one-top-level` and every member path the archive itself lists, link targets included, after `--strip-components`; `TAR_OPTIONS` is read first), other archive extraction and archives written (`unzip -d`, `zip`, `7z -o`, `unrar`, `cpio`, `ar`: the folder they write, not the members), compressors on their file operands (`gzip`, `gunzip`, `bzip2`, `xz`, `zstd`, `lz4` and the like) and downloads (`curl -o`/`--output`/`-O`/`--output-dir`/`-D`/`-c`, `wget -O`/`-P`, and a plain `wget` into the current folder). A writer whose target it cannot name is denied while protected folders are configured: a patch or diff it cannot read (from a pipe of anything but `echo`, `printf` or `cat`, or a file that is not there yet), a tar archive whose members it cannot list (from a pipe or stdin, a file that is not there yet, a format Python's `tarfile` cannot read) while a bare name is protected (with path entries only, the folder it extracts into is checked like the target of `rm -r`), `tar --transform` and bsdtar's `-s`, an archive that may hold absolute paths (`tar -P`, `cpio -i`, `unzip -:`), `tar --to-command`, `curl -K`, `codex apply`. No list of shell writers is complete. Measured on this guard, these classes write into a protected folder unchecked: (1) any command behind a prefix command the guard does not strip, hidden from every rule and not only the protected-folder one (`stdbuf`, `setsid`, `ionice`, `taskset`, `flock`, `strace`, `unshare`, `busybox`, `script -c`, `watch`, `parallel`; it strips `sudo`, `doas`, `env`, `time`, `nice`, `nohup`, `command`, `exec`, `builtin`, `caffeinate` and `timeout`) or in a `trap` string; (2) `find -exec` and `-execdir` with any program but `rm`, `unlink`, `shred` and `mv`; (3) `xargs` whose targets come on stdin (only its own arguments are read); (4) a whole command held in one variable (`$CMD`); (5) programs that write from their own code: `python -c`, `node -e`, `ruby -i`, `awk -i inplace`, `sed`'s `w` command and `s///w`, and a script (`bash x.sh`); (6) writers it does not know, such as `git am` and other git commands that rewrite tracked files, `curl -w '%output{file}'`, `sort -o`, a compiler or converter with an output option, `patch -B` (its backup prefix) and `tar --index-file`; (7) the members of a zip, 7z, rar, cpio or ar archive, and the options `UNZIP` adds (only the folder they extract into is checked); (8) hard links made from a protected file by `rsync --link-dest` or `cpio -pl`, and `rsync --inplace` writing through a hard link; (9) a delete inside a folder that holds a bare-name protected folder, such as `rsync --delete` into its parent (only path entries protect their parents); (10) `sed` under `POSIXLY_CORRECT`, which stops reading options at the first operand (guard.py:5694 `sed_arguments`; fixture r5-sed-posixly-correct); (11) a variable changed through an array subscript (`NAME[0]=value`), and `~` after the command changes `HOME` (the guard expands `~` from the hook's own `HOME`; guard.py:119 `ASSIGN`, :1933 `known_variable`; r5-subscript-assignment, r5-tilde-after-home); (12) a `cd` inside a sourced file or inside `eval` of text the guard cannot read: the variables are unresolved after them, the folder the guard tracks is kept (guard.py:3611-3617; r5-source-cd, r5-eval-cd); (13) `env`'s `NAME=VALUE` words whose name is not a shell name (`env` takes any word with `=`), which hide the command after them from every rule (guard.py:1044 `strip_prefix`; r5-env-nonname-word); (14) a `mapfile` or `readarray` callback (`-C`), run with each line it reads, like `xargs` (guard.py:3435; r5-mapfile-callback); (15) `mktemp`'s own file or folder in a protected folder, through `-p`, `--tmpdir`, a template or a `TMPDIR` that names one (`mktemp` is not a writer the guard knows, guard.py:73; r5-mktemp-own-file); (16) `patch -d <dir>` with a relative `-i`/`--input`, which patch opens after its chdir while the guard reads that name in the folder it tracks (guard.py:4068 `patch_decision`; rv4-patch-d-relative-input); (17) `tar`: members after the first end-of-archive mark with `-i`/`--ignore-zeros` (guard.py:4342 `tar_members`; rv4-tar-ignore-zeros), the sources `--remove-files` deletes when `-T`/`--files-from` lists them (rv4-tar-remove-files-list), a member reached through a symlink the same archive brings, for path entries (rv4-tar-member-symlink), and `--recursive-unlink` replacing a path entry's folder, as `rsync --force` can (guard.py:4457 `tar_targets`, :4276 `rsync_targets`; rv4-recursive-unlink, rv4-rsync-force); (18) `install` and `cp` with `--target` given as an abbreviation of `--target-directory` (guard.py:2714 `destination`; rv4-target-abbrev); (19) `cp -r` or `rsync -a` of a tree that itself holds the protected sub-path, into that path's parent (guard.py:2704; rv4-tree-holds-protected); (20) `cd "$(git rev-parse --show-toplevel)"` resolved to a folder that holds an empty `.git`, or with `core.worktree` set earlier in the same command, a symlink made inside the `mktemp` folder in the same chain, and a relative `TMPDIR` in the hook's environment counted as a temp root (guard.py:2072 `toplevel_value`, :2018 `mktemp_value`, :2585 `own_temp_roots`; rv4-toplevel-empty-git, rv4-toplevel-core-worktree, rv4-mktemp-symlink, rv4-relative-tmpdir); (21) a prefix assignment that `export`, `readonly` or `declare` of the same name makes permanent, which bash keeps after the command while the guard keeps the earlier value (guard.py:4817-4820; rv5-prefix-assignment-export); (22) `sed`'s `-l`/`--line-length`, which takes the next word as its value while the guard does not, so a script option after it can swallow the in-place switch (guard.py:5694-5740 `sed_arguments`; rv5-sed-line-length); (23) a backslash-escaped `$` inside a double-quoted `eval` argument, which the guard reads literally while `eval` expands it (guard.py:3612; rv5-eval-escaped-dollar); (24) a variable that a named-descriptor redirection sets (`{name}>` stores the number of the descriptor it opens in `name`, for the rest of the shell), which the guard does not follow, so `$name` keeps its earlier value, such as the temp folder (guard.py:1178 `descriptor_word`, :1933 `known_variable`; r7-named-fd-sets-variable); and, outside protected folders, (25) `git checkout --` and `git restore` with the work tree's top given as a path (`"$PWD"`, its absolute path), which discard every change while the discard rule refuses only `.` and its spellings (guard.py:2497; r5-git-discard-top). The fixture names are the rows that measured each class (r5 and r7: this guard's fifth and seventh fix rounds, rv4 and rv5: its fourth and fifth reviews). Which hook event codex-cli 0.154.0 sends for an `apply_patch` its shell tool runs is not verified offline; the guard checks it on both routes, the shell command (`pre-bash`) and the patch (`pre-patch`). Neither route reads a working folder from `tool_input` (a `workdir` or `cwd` key there, such as Codex's exec tool takes as a parameter, is ignored): a relative path is placed against the payload's own `cwd`, and a hook cannot see a folder its payload does not carry. Whether codex-cli 0.154.0 sends such a key in its hook input, or runs a command in a folder the payload leaves out, is not verified offline.

A hard link to a file in a protected folder is not made (`ln` without `-s`, `link`, `cp -l`): it would be the protected file under a new name. And while protected folders are configured, a file with more than one hard link is not written in place, by the file tools, a Codex patch (add or update) or the shell (redirects, `tee`, `truncate`, `touch`, `chmod`, `chown`, `shred`, `cp` over it, `dd of=`, a download): its other names cannot be found without searching the disk, and one of them may be in a protected folder. Write a copy and move it over the name instead; deleting or moving a name is fine.

Temp, for recursive deletes, means `/tmp`, macOS's `/var/folders`, and the temp folder the hook runs with (`TMPDIR`, `TEMP` or `TMP`, as Python's `tempfile` reads them, as written and resolved), unless that folder is `/`, your home folder or a folder above it, `projects_root` or a folder above it, inside a project, or in a protected folder.

A write target the guard cannot place is denied whenever protected folders are configured, with a message that names the target and asks for a literal path; "This writes to a protected folder" is kept for a target that resolves into one. Before it gives up, the guard resolves `$HOME` and `$TMPDIR` from the hook's own environment, `$PWD` and `$(pwd)` as the folder it tracks through `cd`, `cd "$(mktemp -d)"` and `cd "$(git rev-parse --show-toplevel)"` (the guard finds the work tree on disk, and checks the old folder too, because a failed command prints nothing and `cd ""` stays put), and a variable set from `$(mktemp ...)` or `$(git rev-parse --show-toplevel)` right before `&&`, for as long as that `&&` chain runs (`d=$(mktemp -d) && tar -xf a.tar -C "$d"`; after `;` the variable may be empty, so it is unknown again). `mktemp` makes its folder in `-p`'s folder, else `$TMPDIR`, else `/tmp`, or in the current folder for a template without those, as GNU and BSD `mktemp` do; a delete of it is a delete in temp only when that folder is a temp root as defined above. Known unquoted paths pass only when their exact value is one nonempty word without shell whitespace or globs and IFS has not changed. Anything else (a variable the command never sets, `$(dirname ...)`, `$(date ...)`, a loop variable, `${VAR:-default}`) stays unresolved. A variable the command changes in a way the guard does not follow is unresolved from that point, never its earlier value: `NAME+=value` (alone, after `export`, `declare` and the like, or in front of a command, where it is an assignment like `NAME=value`), `mapfile` and `readarray`, and `.` or `source` of a file (also behind `command` or `builtin`, and from `/dev/stdin`) or `eval` of text the guard cannot read, after which every variable is unresolved, `$HOME` and `$TMPDIR` included, and `$(pwd)`, `$(mktemp ...)` and `$(git rev-parse --show-toplevel)` are no longer computed (the file can define them as functions or change `PATH`).

The same folders are closed to the file tools. `install.sh --sync` writes an `Edit`, `Write`, `MultiEdit` and `NotebookEdit` deny rule for every `protected_dirs` entry, and the file-tool hook (`budget.py`) checks every Claude Code file write and every path of a Codex `apply_patch` (added, updated, deleted, and both ends of a move) against them, as written and with symlinks resolved. The patch is read with Codex's own grammar, measured on codex-cli 0.154.0: a header line is matched after trimming its leading and trailing whitespace, and its path is the rest of the line as Codex opens it (a leading `~` there is a folder name, and is checked both ways). Every header-like line (any case or spacing) has its path checked too, and a patch the guard cannot read, or one that names no file, is denied.

Two more hooks guard the instruction files. The budget hook denies edits that add log entries to an instruction file or push it past its line budget: the rulebook 120 lines, each adapter 60, a repo's AGENTS.md 150, a CLAUDE.md that imports AGENTS.md 40, each `.claude/rules` file 80. The Stop hook pushes back once when a turn ends by handing work to you that the agent could do.

The guards fail closed. In both tools, the guard (`guard.py`) and the file-tool and patch guard (`budget.py`, Codex `pre-bash` and `pre-patch`) deny a call whose hook input is not valid JSON, and a guard exception prints a denial and logs to `local/learning/hook-errors.log`. A `local/config.json` that exists but cannot be used (not valid JSON, not a JSON object, not readable, a setting of the wrong JSON type, or a key given twice, see the Config reference) does not fall back to the defaults for the guards: they deny every call they check with one line naming the file and the repair, until it is fixed. Editing that file with the file tools is the one write they let through, so it can be repaired; the advisory hooks run on the defaults, and a missing `config.json` still means the defaults. Their Claude Code hook commands carry no `|| true`: if the script cannot start or crashes, the command exits 2, which Claude Code treats as a block. In Codex, the adapter denies when the guard script exits without a decision or times out; it stops the guard 1.5 seconds before Codex's own hook timeout (10 seconds for the guards), so the deny is printed before Codex kills the hook, and a patch too big to check in that time is denied (reading and parsing it count: every loop over the patch reads the clock). The denial names the way out: fix the Python the hook runs, or remove the kit's hooks with `install.sh --uninstall`. Claude Code treats a hook it kills on its own timeout as a non-blocking error, so the guard keeps its own analysis deadline (7 seconds) well inside the 30-second hook timeout and denies when it runs out. Every hook reads its input only up to a bound before parsing it: 2 MiB for the shell, agent and SQL guard, 16 MiB for file writes and patches, which carry content. A bigger payload is denied by the guards and ignored by the advisory hooks. A Codex patch is checked in one process, however many files it touches. The advisory hooks fail open, because they never decide a call: capture (`capture.py`, the learning loop), `session_start.py` and the Stop hook (`stop_steps.py`) keep `|| true`, and their errors only go to the log. Neither layer covers commands run inside scripts (`bash x.sh`, `python -c`), MCP tools other than SQL ones, or hosted tools. The hooks stop accidents, not a determined agent: an agent with shell access can edit `local/config.json` or `local/AGENTS.md` like any other file, so review what your agents change there.

## The learning loop

```
 sessions (Claude Code, Codex)
   | corrections, interrupts, denied commands, /learn <lesson>
   v
 local/learning/inbox/*.jsonl          capture: raw, local, never loaded into a session
   | /learn review: mine transcripts, build a bundle
   v
 curator (Opus, high) -------------->  local/learning/proposals/<date>.md   (at most 7)
   |
 you: yes / no / edit
   v
 bin/apply.py                          exact one-bullet edits, budget check, ledger, commit in local/
   v
 local/AGENTS.md  (or local/claude.md, local/codex.md)
   | install.sh --sync
   v
 ~/.claude/CLAUDE.md, ~/.codex/AGENTS.md      the next session runs with the lesson
```

Hooks capture corrections in both tools without being asked. `/learn review` mines new signals, the curator drafts at most seven proposals with the evidence, a test for when each rule should and should not fire, and a review date. You answer yes, no or an edited wording in one message. Agents cannot run `apply.py` themselves; the skill hands you the one command. `/learn prune` runs monthly and proposes removing rules that stopped earning their line. The ledger in `local/learning/ledger.md` records every decision, so a rejected rule does not come back without new evidence.

## Config reference

`local/config.json` is yours. Keys that start with `_` are ignored, and so are keys the kit does not know. Hooks read the file on every run. A list-valued key given as one string is a one-item list (`"protected_dirs": "client-exports"` is `["client-exports"]`) for every hook and for the generated deny rules. Every key below must have its JSON type: a string, `true`/`false`, a number, a string or a list of strings, or an object of the listed keys (`pr_gate`, `routing`, `codex`, `learning`); `protected_supabase` maps refs to note strings or lists refs, `codex.models` maps roles to model strings and `pr_gate.test_commands` maps repos to lists of strings. A value of another type (`null` included), a list member that is not a string, or a key given twice in one object (JSON would keep the last value without a word; keys that start with `_` may repeat) is a config error, exactly like a file that is not JSON: the guards deny every call they check with one line naming the setting and the type it needs, and the advisory hooks keep that setting's default. A blank string in a list is dropped. Keys that shape generated files (`protected_dirs` deny rules, `permission_mode`, `auto_mode_environment`, `codex`) take effect after `bash install.sh --sync`.

| Key | Default | Meaning |
|---|---|---|
| `user_name` | `""` | How instructions and hook messages address you. Empty reads as "the user". |
| `projects_root` | `""` | The folder holding your repos. The pre-commit hook is installed there and `/worktree` puts worktrees there. Empty switches both off and worktrees go next to their repo. |
| `protected_dirs` | `[]` | Read-only data, for every file-writing tool, Codex patches and the shell writers the guard knows (The guard hook lists them, and the measured classes of writes it does not check). A bare name (`client-exports`) matches that folder name anywhere; a path (`~/clients/acme/data`) also protects its parent folders from moves and deletes. Include path entries for actual locations and symlink aliases you use. |
| `protected_supabase` | `{}` | Supabase project ref mapped to a one-line note. Schema changes are denied unless they go through `scripts/deploy`. |
| `gated_models` | `["fable"]` | Subagent models that need your yes. Claude Code asks you before spawning one, the `advisor` agent included. The guard checks the model the subagent will run on: the call's `model`, else the `model:` line of every definition that could be the agent (the managed folder, each `.claude/agents` from the session folder up to the repo root, yours, the kit's, all with their subfolders, and plugin agents as `plugin:name`, with a plugin's subfolders joined by colons), else the built-in agent's documented model, else `CLAUDE_CODE_SUBAGENT_MODEL`; a named agent that nothing defines asks, because its model is unknown; a call with no `subagent_type` is judged by a `general-purpose` definition when there is one; the frontmatter is read as YAML reads it (quoted keys, the escapes of double-quoted keys and values, `|` and `>` scalars, values on the next line, tags, anchors, a model line however far down, blank lines before the block, every value of a repeated key), and a definition whose block cannot be read (not UTF-8, no closing `---`, a line that is not `key: value`) asks; `inherit` is the main model, and an alias also counts under the id its `ANTHROPIC_DEFAULT_*_MODEL` variable maps it to. |
| `stop_hook` | `true` | The Stop hook pushes back once when a turn ends by handing work to you. |
| `icloud_warning` | `true` | macOS: warn when a repo sits in iCloud-synced Desktop or Documents. |
| `spend_limit_usd` | `5` | What an agent may spend per action without asking. Used in the messages. |
| `permission_mode` | `""` | Claude's `defaultMode` to set: `auto`, `acceptEdits` or `bypassPermissions`. Empty leaves yours alone. |
| `auto_mode_environment` | `[]` | Extra lines for Claude's auto mode environment, such as your GitHub user and deploy targets. |
| `pr_gate.enabled` | `true` | Turn the merge gate on or off. |
| `pr_gate.branches` | `["main", "master", "production"]` | Base branches that count as deploy branches. |
| `pr_gate.repos` | `"*"` | `"*"` for every repo, or a list of `"owner/repo"`. |
| `pr_gate.reviewers` | `[]` | GitHub logins whose verdict comments count. Empty means your signed-in gh user. |
| `pr_gate.trust_codex_bot` | `false` | Count a review by Codex's GitHub app on the head commit as the Codex verdict. |
| `pr_gate.allow_single_on_unavailable` | `false` | Allow one real PASS plus passing full tests when the other provider is confirmed unavailable. A BLOCK still holds. |
| `pr_gate.test_commands` | `{}` | GitHub repo name to full test command argument array, for example `{"acme/shop": ["python3", "-m", "unittest", "discover", "-s", "tests"]}`. Required for the outage fallback. |
| `routing.claude_week_limit_pct` | `80` | Past this share of Claude's weekly limit, new lanes go to Codex. |
| `codex.models` | `{}` | Role (`explorer`, `worker`, `verifier`, `reviewer`, or the Claude names `Explore`, `worker`, `verifier`, `reviewer`) to Codex model name. Empty means no model line, so Codex uses its default. |
| `learning.retention_days` | `90` | Captured signals in `learning/inbox/` and review bundles in `learning/review/` older than this many days are purged (on every capture, `learn.py mine`, `bundle` and `purge`). `0` keeps them forever. |
| `codex.pin_memories_off` | `false` | Write `memories = false` into Codex's config. Only done while no Codex process runs; on Python without tomllib only in simple files, otherwise it says how to set it by hand. Uninstall undoes it. |

## Updating

```
bash ~/agent-core-kit/install.sh --update v1.4.0        # a release tag, or a full 40-character commit id
```

`--update` never runs a moving `main`. It fetches `origin` (its branches, and its tags into `refs/agent-core/origin-tags/`,
so a tag that moved upstream never overwrites or hides yours) and refuses a branch name, a revision expression (`v1~1`, `v1^`, `v1@{0}`: not a tag name), a tag that is not on origin or
that points to another commit there than here, and a commit id that no origin branch or tag contains. A failed fetch
is reported with git's reason. Then it resolves the tag or commit, says whether a tag's signature checks out, and prints the new commits and the full diff of every file the installer
manages (`install.sh`, `bin/`, `claude/`, `adapters/`, `skills/`, `templates/`, `vendor/`, `tools/`). Nothing changes
until you confirm that exact commit: type its first 12 characters at the prompt, or rerun with
`--confirm <full commit id>`. Then it records the version snapshot (the commit installed before and the new one) in
`local/versions.json`, checks the commit out (detached) and runs that version's `install.sh --sync`, whose backup
(`local/backups/<timestamp>-update/`) holds every installed file it replaced, the kit's own unchanged copies included.
If the sync fails, it rolls itself back and the previous commit is checked out again.

`bash ~/agent-core-kit/install.sh --rollback` checks out the version installed before the last update and syncs it
(a last `versions.json` row that does not name both commits stops it, changing nothing);
`--restore <timestamp>-update` puts back the exact files that update replaced. The kit folder must have no changes to
tracked files; `local/` and `build/` are ignored.

`--sync` rebuilds the generated files and copies the kit's agents, skills and hooks. It leaves your rulebook and config alone; it only updates `local/install-state.json` and appends to `local/.gitignore` each sensitive path it does not list yet (backups, install state and versions, the learning inbox, review bundles, learning state and logs), once, after your own lines. `bash install.sh --check` lists any drift between the kit and what is installed.

Codex files other than its `AGENTS.md` (agents, hooks, rules, the memories pin) are written only while no Codex process is running, and the desktop app counts. If Codex is open, `--sync` says which files are waiting; quit Codex and run it again. Codex asks you to trust changed hooks again in `/hooks`.

## Uninstall and restore

- `bash install.sh --uninstall` takes the kit's hooks and permission rules out of `~/.claude/settings.json` and `~/.codex/hooks.json`, and moves the generated `CLAUDE.md` and `AGENTS.md`, the kit's agents, hooks, skills and Codex rules into `local/backups/<timestamp>-uninstall/`. It then puts back what install changed: your own `CLAUDE.md` and `AGENTS.md` (through symlinks), `defaultMode`, the ask rules a bypass setup dropped, the model, env and `cleanupPeriodDays` values the kit set, the Codex memories pin, and anything `--clean-slate` moved aside. A value you changed yourself since install is kept and named. Nothing is deleted. `local/` and the kit folder stay. The Codex plugin for Claude Code stays installed; remove it with `claude plugin uninstall codex@openai-codex --scope user`.
- `bash install.sh --restore <name>` puts back the files from `local/backups/<name>/`. The first install's backup holds what it replaced, such as your own `CLAUDE.md` and `settings.json`. An uninstall backup restores the kit. What was in place before a restore goes into a `<timestamp>-before-restore` backup, so a restore can be undone.

## Privacy

`local/` stays on your machine. The kit's `.gitignore` excludes it, and it is its own git repo: keep it off public remotes. The learning inbox holds the text of prompts the hooks flagged as corrections, and review bundles quote them, so treat those folders like your shell history; `local/.gitignore` keeps them, the backups, the install state and the hook log out of `local/`'s commits. Before anything is stored, capture and mining redact secret-like strings (tokens, keys, private key blocks, credential assignments) with the same patterns `pr_review.py` uses: named assignments (`password=`, `passphrase=`, `pwd=`, `auth=`, `credentials:` and the like), credential flags followed by a space (`--password X`, `--token X`, `--secret-key X`), MySQL `-p<value>`, registry logins (`docker login -p X` and the like), archive passwords (`zip -P`, `unzip -P`, `7z -p`), `curl -u user:password`, Authorization headers and Basic credentials, Cookie headers, URL userinfo (an empty user, as in `redis://:X@host`, and a token as the whole userinfo included), npm's `_authToken=` and `_auth=`, JWTs, private keys, and the GitHub, Anthropic/OpenAI-style, AWS, Slack (tokens and webhook URLs), Stripe, GitLab, npm, Google and Telegram token shapes. After a bare `auth:` or `key:` an ordinary word stays ("fix auth: token refresh", "the primary key: id"); a value with a digit, a symbol, inner capitals or 16 characters is redacted. Prose ("my password is X") is not recognised, and review bundles redact again, which also covers records stored by an earlier kit. Learning files are created 0600 in 0700 folders whatever your umask, and records older than `learning.retention_days` (90 by default) are purged; `python3 bin/learn.py purge` does it on demand. Mining reads Claude Code and Codex transcripts and never changes them. `pr_review.py` redacts secret-like strings (tokens, keys, private key blocks) from a review before posting it as a PR comment. Nothing in the kit sends data anywhere by itself; the curator reads signals inside a normal Claude session when you run `/learn review`, and it is told never to quote captured text in a proposal.

## Licence

Apache-2.0. See `LICENSE` and `NOTICE`.

`vendor/codex-plugin-cc` is OpenAI's Codex plugin for Claude Code (Apache-2.0, with its own `LICENSE` and `NOTICE`), pinned at commit `db52e28f4d9ded852ab3942cea316258ae4ef346`. The kit changes four things in it:

1. `agents/codex-rescue.md`: "Proactively" and the "Do not wait for the user" line are removed, so Claude only hands work to Codex when asked.
2. Rescue is read-only unless the request carries `--write`. The change is in the agent, in `commands/rescue.md` and in two lines of `skills/codex-cli-runtime/SKILL.md` that defaulted to write.
3. `commands/rescue.md` and `commands/setup.md` get `disable-model-invocation: true`, so only you can start them.
4. `commands/setup.md` loses `Bash(npm:*)` and the install block, so the plugin never installs Codex itself.
