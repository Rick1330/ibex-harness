# shellcheck shell=bash
# v1-bootstrap-dir.sh — the single resolver for the v1 bootstrap bind directory.
#
# infra/compose/v1-single-node/compose.yml mounts
# ${IBEX_V1_BOOTSTRAP_DIR:-./bootstrap} at /run/ibex, and the one-shot bootstrap
# service writes the one-time admin PAT there. Every consumer of that value —
# dev-tool's Compose wrapper, its PAT reader, gen-v1-secrets.sh and any future
# second consumer — calls this library, so the mount source and the reader
# cannot resolve to different directories.
#
# Precedence is Compose's, with the profile .env as the interpolated env file:
#
#   * a non-empty value in the process environment wins outright;
#   * a set-but-empty process value takes the profile default and does NOT fall
#     through to the env file. Compose lets a shell value win over the env file
#     even when it is empty, and `:-` then supplies the default. Measured with
#     Docker Compose v5.3.1 against an env file carrying another directory:
#
#       IBEX_V1_BOOTSTRAP_DIR= docker compose -f compose.yml \
#         --env-file .env config        # source: <project>/bootstrap
#       env -u IBEX_V1_BOOTSTRAP_DIR docker compose ... \
#         config                        # source: <env file value>
#
#     Reproducing that is not cosmetic: if this resolver returned the env-file
#     value where Compose renders the default, the pre-start render check in
#     dev-tool.sh would block a start Compose would have completed.
#   * otherwise a non-empty value in the selected env file (read with
#     lib/dotenv.py, which already encodes Compose's parsing rules);
#   * otherwise the profile default, infra/compose/v1-single-node/bootstrap.
#
# The default and an operator override are held to different rules, deliberately:
#
#   * the profile default keeps the legacy behaviour: it is created when absent
#     and tightened to 0700 as the previous flow did, and it is not subjected to
#     the canonicality, owner or mode refusals. A checkout reached through a
#     symlinked ancestor (a symlinked HOME, a bind-mounted home, a symlinked
#     worktree) therefore keeps working. The default's own leaf is the one
#     exception: chmod follows a symlink, so a link at the leaf is refused before
#     anything is created or tightened instead of being operated through.
#   * an operator override is strictly validated and refused rather than
#     repaired. Nothing is created and no mode is changed until every check has
#     passed: a symlinked component, a non-canonical path, a foreign owner or a
#     wrong mode is refused, never fixed. A rejected override leaves the
#     filesystem exactly as it was, and the message says so and names the reason.
#
# Relaxed preparation is chosen in dev-tool.sh by the teardown path itself, never
# by an environment variable, so nothing in the invoking environment can start an
# unvalidated bind source.
#
# Preparation is split in two so a start can prove the provider renders the value
# first: v1_bootstrap_dir_plan validates without touching the filesystem, and
# v1_bootstrap_dir_materialize acts on the planned value alone. A start (after
# its render proof), the secret generator's deliberate creation call, and the
# explicit `v1 bootstrap-dir-create` command materialise; the journey calls that
# command after its own rendered-bind proof. Every build and every PAT read
# plans, validates and creates nothing. Inspection is not uniform:
# `v1 bootstrap-dir` plans and validates
# (including an existing override's owner and mode), while
# `v1 bootstrap-bind-source` only renders the value the provider would mount and
# validates nothing, so it can print a value a start would refuse.

: "${V1_BOOTSTRAP_LIB_ROOT:=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)}"
: "${V1_BOOTSTRAP_ENV_FILE:=$V1_BOOTSTRAP_LIB_ROOT/infra/compose/v1-single-node/.env}"
: "${V1_BOOTSTRAP_DOTENV:=$V1_BOOTSTRAP_LIB_ROOT/infra/scripts/lib/dotenv.py}"

v1_bootstrap_dir_profile_default() {
  printf '%s\n' "${V1_BOOTSTRAP_LIB_ROOT%/}/infra/compose/v1-single-node/bootstrap"
}

# v1_bootstrap_dir_reject REASON VALUE ORIGIN writes one refusal to stderr.
# VALUE is quoted with %q so a value carrying control bytes cannot rewrite the
# operator's terminal, and the message states that the filesystem is untouched.
v1_bootstrap_dir_reject() {
  local reason="$1" value="$2" origin="$3"
  printf 'IBEX_V1_BOOTSTRAP_DIR=%q (from %s) is not usable: %s; nothing was created or modified\n' \
    "$value" "$origin" "$reason" >&2
}

# v1_bootstrap_dir_env_file_value prints the env file's value exactly as the
# reader emitted it: the value followed by the one terminating newline the reader
# adds. It must be captured with v1_bootstrap_dir_env_file_capture, never with a
# bare command substitution, because `$(...)` strips every trailing newline and
# would delete a newline the env file's quoted value legitimately carries. A
# parse failure (a broken ${...:?} expression in the file) is a non-zero exit,
# never an empty value: an empty read would be taken as "not configured" and
# silently select the default.
v1_bootstrap_dir_env_file_value() {
  [[ -f "$V1_BOOTSTRAP_ENV_FILE" ]] || return 0
  python3 "$V1_BOOTSTRAP_DOTENV" IBEX_V1_BOOTSTRAP_DIR <"$V1_BOOTSTRAP_ENV_FILE"
}

# v1_bootstrap_dir_env_file_capture sets V1_BOOTSTRAP_DIR_FILE_VALUE to the env
# file's value with only the reader's own terminating newline removed, so a value
# that legitimately ends in a newline (a double-quoted "\n") or in a space keeps
# every byte Compose would interpolate. A sentinel after the reader's output
# stops command substitution from trimming, and the reader's status is carried
# past it so a parse failure is still a failure rather than an empty value.
# Returns 1 when the reader fails.
v1_bootstrap_dir_env_file_capture() {
  local raw rc
  # `|| rc=$?` keeps the reader's failure from aborting the substitution under
  # `set -e` before the sentinel is written, so a failed read is still reported
  # as a failure instead of being mistaken for an empty value.
  raw="$(
    rc=0
    v1_bootstrap_dir_env_file_value || rc=$?
    printf '\001%s' "$rc"
  )"
  rc="${raw##*$'\001'}"
  raw="${raw%$'\001'*}"
  if [[ "$rc" != 0 ]]; then
    return 1
  fi
  V1_BOOTSTRAP_DIR_FILE_VALUE="${raw%$'\n'}"
  return 0
}

# v1_bootstrap_dir_effective_vars sets, in the caller's shell:
#   V1_BOOTSTRAP_DIR_VALUE       the value Compose would interpolate
#   V1_BOOTSTRAP_DIR_ORIGIN      where it came from, for messages
#   V1_BOOTSTRAP_DIR_IS_DEFAULT  1 when the profile default was selected
# The env file is read only when the process environment does not set the
# variable, which is Compose's precedence. Returns 1 when the env file cannot be
# parsed, so no caller mistakes a failed read for "unset".
v1_bootstrap_dir_effective_vars() {
  V1_BOOTSTRAP_DIR_VALUE="$(v1_bootstrap_dir_profile_default)"
  V1_BOOTSTRAP_DIR_ORIGIN="the profile default"
  V1_BOOTSTRAP_DIR_IS_DEFAULT=1

  if [[ -n "${IBEX_V1_BOOTSTRAP_DIR+set}" ]]; then
    V1_BOOTSTRAP_DIR_ORIGIN="the process environment"
    if [[ -n "$IBEX_V1_BOOTSTRAP_DIR" ]]; then
      V1_BOOTSTRAP_DIR_VALUE="$IBEX_V1_BOOTSTRAP_DIR"
      V1_BOOTSTRAP_DIR_IS_DEFAULT=0
    else
      V1_BOOTSTRAP_DIR_ORIGIN="the process environment (set but empty, so Compose's :- takes the profile default)"
    fi
    return 0
  fi

  V1_BOOTSTRAP_DIR_ORIGIN="the profile env file $V1_BOOTSTRAP_ENV_FILE"
  if ! v1_bootstrap_dir_env_file_capture; then
    return 1
  fi
  if [[ -n "$V1_BOOTSTRAP_DIR_FILE_VALUE" ]]; then
    V1_BOOTSTRAP_DIR_VALUE="$V1_BOOTSTRAP_DIR_FILE_VALUE"
    V1_BOOTSTRAP_DIR_IS_DEFAULT=0
  else
    V1_BOOTSTRAP_DIR_ORIGIN="the profile default"
  fi
  return 0
}

# v1_bootstrap_dir_effective_value prints only the effective value, validated by
# nothing. A caller that may not refuse (a render, a message) uses it.
v1_bootstrap_dir_effective_value() {
  v1_bootstrap_dir_effective_vars || return 1
  printf '%s\n' "$V1_BOOTSTRAP_DIR_VALUE"
}

# v1_bootstrap_dir_is_mount_source VALUE succeeds when VALUE parses as the source
# of the profile's mount, `${IBEX_V1_BOOTSTRAP_DIR:-./bootstrap}:/run/ibex:Z`.
#
# Compose parses that spec for `down` and `stop` as well as for `up`: an
# interpolated value with a colon splits the short syntax ("too many colons"),
# and a value Compose does not treat as a path becomes a named volume
# ("undefined volume"). Both fail the command with rc=1, so forwarding an
# unusable override strands the stack instead of stopping it. Measured with
# Docker Compose v5.3.1: `relative/dir` and `a:b:c:d` both failed `down`, while
# an absolute path and the empty value (which `:-` turns into the default) did
# not.
#
# Only a source Compose treats as a path is accepted. Relative path forms that
# Compose recognises (`.`, `..`, `./...`, `../...`, `~`, `~/...`) are accepted
# too: the mount may resolve elsewhere, but teardown targets the project by the
# `name: ibex-v1-single-node` the profile fixes, so only parsing matters here.
v1_bootstrap_dir_is_mount_source() {
  local value="$1"
  [[ -n "$value" ]] || return 1
  [[ "$value" != *$'\n'* && "$value" != *$'\r'* ]] || return 1
  [[ "$value" != *:* ]] || return 1
  case "$value" in
    /* | . | .. | ./* | ../* | '~' | '~/'*) return 0 ;;
    *) return 1 ;;
  esac
}

# v1_bootstrap_dir_has_symlink PATH succeeds when any component of PATH is a
# symbolic link. Missing components are not links, so a path under a directory
# that does not exist yet passes; every component that does exist is checked.
v1_bootstrap_dir_has_symlink() {
  local path="$1" prefix="" part
  local -a parts
  IFS='/' read -r -a parts <<<"$path"
  for part in "${parts[@]}"; do
    [[ -n "$part" ]] || continue
    prefix="$prefix/$part"
    if [[ -L "$prefix" ]]; then
      return 0
    fi
  done
  return 1
}

# v1_bootstrap_dir_stat_dir PATH ORIGIN refuses an explicit override unless it
# is absent or a directory owned by the effective user with mode 0700. It never
# changes an existing directory: a wrong owner or mode is a refusal, because
# chmod-ing a directory an operator pointed at is not this resolver's decision to
# make.
v1_bootstrap_dir_stat_dir() {
  local path="$1" origin="$2" owner mode
  [[ -e "$path" || -L "$path" ]] || return 0
  if [[ ! -d "$path" ]]; then
    v1_bootstrap_dir_reject "it exists and is not a directory" "$path" "$origin"
    return 1
  fi
  if ! owner="$(stat -c %u -- "$path" 2>/dev/null)" || ! mode="$(stat -c %a -- "$path" 2>/dev/null)"; then
    v1_bootstrap_dir_reject "it exists and cannot be inspected" "$path" "$origin"
    return 1
  fi
  if [[ "$owner" != "$EUID" ]]; then
    v1_bootstrap_dir_reject "it is owned by uid $owner, not the effective uid $EUID (refusing rather than changing ownership)" "$path" "$origin"
    return 1
  fi
  if [[ "$mode" != "700" ]]; then
    v1_bootstrap_dir_reject "it has mode $mode, expected 0700 (refusing rather than changing the mode)" "$path" "$origin"
    return 1
  fi
  return 0
}

# v1_bootstrap_dir_check_default_leaf PATH ORIGIN refuses a symbolic link or any
# other non-directory at the profile default's own leaf, and names what it found.
#
# `mkdir -p` succeeds on an existing symlink and `chmod` follows it, so a link
# there turned the 0700 tightening into a chmod of its target: pointed at the
# checkout root that reproduced 0775 -> 0700, and as root it would have
# chmod-ed '/'. A regular file (or a fifo, socket or device) at that path is not
# a directory the mount could use either: `mkdir -p` fails on it and `chmod`
# changes its mode, so planning reported it as usable and the refusal arrived
# only later, from a start, after the value had been announced. Both cases are
# read-only refusals, so planning and preparing share them: a command that only
# plans refuses the value a start would.
v1_bootstrap_dir_check_default_leaf() {
  local path="$1" origin="$2" kind
  if [[ -L "$path" ]]; then
    v1_bootstrap_dir_reject "the profile default itself is a symbolic link, and it is not operated through" "$path" "$origin"
    return 1
  fi
  if [[ -e "$path" && ! -d "$path" ]]; then
    if kind="$(stat -c %F -- "$path" 2>/dev/null)"; then
      v1_bootstrap_dir_reject "it exists as a $kind, not a directory, and it is not replaced" "$path" "$origin"
    else
      v1_bootstrap_dir_reject "it exists and is not a directory, and it is not replaced" "$path" "$origin"
    fi
    return 1
  fi
  return 0
}

# v1_bootstrap_dir_prepare_default PATH ORIGIN applies the legacy behaviour to the
# profile default: create it when absent (with any missing parent), then tighten
# it to 0700. It deliberately skips the canonicality, owner and mode checks that
# apply to an explicit override: the default lives inside the checkout, and a
# checkout may be reached through a symlinked ancestor, which stays supported.
#
# The leaf itself may be neither a symbolic link nor any other non-directory
# (v1_bootstrap_dir_check_default_leaf), and the test runs before mkdir and
# chmod, so a refusal leaves the filesystem untouched.
v1_bootstrap_dir_prepare_default() {
  local path="$1" origin="$2"
  v1_bootstrap_dir_check_default_leaf "$path" "$origin" || return 1
  if ! mkdir -p -- "$path" 2>/dev/null; then
    printf 'IBEX_V1_BOOTSTRAP_DIR=%q (from %s) could not be created\n' "$path" "$origin" >&2
    return 1
  fi
  if ! chmod 0700 -- "$path" 2>/dev/null; then
    printf 'IBEX_V1_BOOTSTRAP_DIR=%q (from %s) could not be tightened to mode 0700\n' "$path" "$origin" >&2
    return 1
  fi
  printf '%s\n' "$path"
}

# v1_bootstrap_dir_canonical_override PATH ORIGIN prints PATH after proving it is
# an absolute, ASCII-only, canonical path without '..', '//' or a symlinked
# component, that lies strictly inside a root this user owns, outside the
# profile's own bootstrap directory, and is neither '/' nor HOME.
v1_bootstrap_dir_canonical_override() {
  local path="$1" origin="$2" requested="$1" home profile profile_real canonical root permitted=0
  local -a roots=()

  # HOME may be unset: a unit can configure only XDG_STATE_HOME or TMPDIR. The
  # empty-safe form keeps `set -u` from aborting every override with "HOME:
  # unbound variable"; an unset HOME is simply not a permitted root.
  home="${HOME-}"
  home="${home%/}"
  if [[ "$path" != /* ]]; then
    v1_bootstrap_dir_reject "it must be an absolute path" "$path" "$origin"
    return 1
  fi
  if [[ "$path" == "/" ]]; then
    v1_bootstrap_dir_reject "it must not be the filesystem root" "$path" "$origin"
    return 1
  fi
  # Pin the match to the C locale: under a UTF-8 locale the bracket ranges are
  # collation-aware and admit non-ASCII bytes, so a UTF-8 path would pass a
  # check whose message says ASCII-only.
  if ! ( LC_ALL=C; [[ "$path" =~ ^/[A-Za-z0-9._/-]+$ ]] ); then
    v1_bootstrap_dir_reject "it may contain only ASCII letters, digits, '.', '_', '/' and '-' (no spaces, ':', ',', or non-ASCII characters)" "$path" "$origin"
    return 1
  fi
  if [[ "$path" == *"//"* ]]; then
    v1_bootstrap_dir_reject "it must not contain '//'" "$path" "$origin"
    return 1
  fi
  if [[ "$path" == *".."* ]]; then
    v1_bootstrap_dir_reject "it must not contain '..'" "$path" "$origin"
    return 1
  fi
  if v1_bootstrap_dir_has_symlink "$path"; then
    v1_bootstrap_dir_reject "no component of it may be a symbolic link" "$path" "$origin"
    return 1
  fi

  # A trailing slash is normalised, then the normalised form must be its own
  # canonical form: realpath's answer is what Compose renders as the source.
  path="${path%/}"
  if ! canonical="$(realpath -m -- "$path" 2>/dev/null)"; then
    v1_bootstrap_dir_reject "it cannot be canonicalised" "$path" "$origin"
    return 1
  fi
  if [[ "$canonical" != "$path" ]]; then
    v1_bootstrap_dir_reject "it must already be canonical ($path resolves to $canonical)" "$path" "$origin"
    return 1
  fi
  if [[ "$canonical" == "/" ]]; then
    v1_bootstrap_dir_reject "it must not be the filesystem root" "$requested" "$origin"
    return 1
  fi
  if [[ -n "$home" && "$canonical" == "$home" ]]; then
    v1_bootstrap_dir_reject "it must not be HOME itself" "$canonical" "$origin"
    return 1
  fi
  profile="$(v1_bootstrap_dir_profile_default)"
  # The default keeps whatever form the checkout was reached by, which may be a
  # symlinked ancestor, while an override is canonical. Comparing the two
  # textually missed an override that names the default's real path, so only the
  # comparison target is canonicalised: the default itself is still returned and
  # rendered in its original form.
  profile_real="$(realpath -m -- "$profile" 2>/dev/null)" || profile_real="$profile"
  case "$canonical/" in
    "${profile_real%/}/"*)
      v1_bootstrap_dir_reject "it must not be, or lie inside, the profile bootstrap directory $profile, which belongs to the ordinary profile" "$canonical" "$origin"
      return 1
      ;;
  esac

  [[ -n "$home" ]] && roots+=("$home")
  [[ -n "${XDG_STATE_HOME:-}" ]] && roots+=("${XDG_STATE_HOME%/}")
  [[ -n "${XDG_RUNTIME_DIR:-}" ]] && roots+=("${XDG_RUNTIME_DIR%/}")
  [[ -n "${TMPDIR:-}" ]] && roots+=("${TMPDIR%/}")
  for root in "${roots[@]}"; do
    [[ "$root" == /* ]] || continue
    [[ -n "$root" ]] || continue
    if [[ "$canonical" == "$root"/* ]]; then
      permitted=1
      break
    fi
  done
  if (( ! permitted )); then
    v1_bootstrap_dir_reject "it must lie inside HOME, XDG_STATE_HOME, XDG_RUNTIME_DIR or TMPDIR, and not be one of them" "$canonical" "$origin"
    return 1
  fi
  printf '%s\n' "$canonical"
}

# v1_bootstrap_dir_create_override PATH ORIGIN creates only the leaf of an
# operator override with mkdir -m 0700, then re-stats it. Only called after every
# check has passed. It does not create missing parents: install -d would create
# them with the caller's umask, and a group- or world-writable ancestor would then
# hold the credential directory. A missing parent is a refusal, and no directory
# above the permitted leaf is ever created or chmodded.
v1_bootstrap_dir_create_override() {
  local path="$1" origin="$2" owner mode
  if [[ ! -d "$path" ]] && ! mkdir -m 0700 -- "$path" 2>/dev/null; then
    v1_bootstrap_dir_reject "it could not be created with mode 0700 (its parent must already exist; missing parents are not created)" "$path" "$origin"
    return 1
  fi
  if ! owner="$(stat -c %u -- "$path" 2>/dev/null)" || ! mode="$(stat -c %a -- "$path" 2>/dev/null)"; then
    printf 'IBEX_V1_BOOTSTRAP_DIR=%q (from %s) was created but cannot be inspected; remove it before retrying\n' \
      "$path" "$origin" >&2
    return 1
  fi
  if [[ "$owner" != "$EUID" || "$mode" != "700" ]]; then
    printf 'IBEX_V1_BOOTSTRAP_DIR=%q (from %s) was created, but it is owned by uid %s with mode %s (expected uid %s and 0700); remove it before retrying\n' \
      "$path" "$origin" "$owner" "$mode" "$EUID" >&2
    return 1
  fi
  return 0
}

# v1_bootstrap_dir_read_effective runs v1_bootstrap_dir_effective_vars and turns
# an unreadable env file into one refusal, so every caller reports the same
# reason instead of mistaking a failed read for "not configured".
v1_bootstrap_dir_read_effective() {
  v1_bootstrap_dir_effective_vars && return 0
  printf 'cannot read IBEX_V1_BOOTSTRAP_DIR from %s; refusing to choose a bootstrap directory\n' "$V1_BOOTSTRAP_ENV_FILE" >&2
  return 1
}

# v1_bootstrap_dir_plan prints the directory v1_bootstrap_dir_resolve would use,
# after every validation and before anything is created, tightened or refused for
# its absence. It never mutates the filesystem: every command that is not a start
# or the secret generator plans, and only a start (after its render proof) or the
# deliberate secret generation materialises the printed value.
v1_bootstrap_dir_plan() {
  local canonical=""
  v1_bootstrap_dir_read_effective || return 1
  if (( V1_BOOTSTRAP_DIR_IS_DEFAULT )); then
    # The default is created when materialised, but a symbolic link or another
    # non-directory at its leaf is refused here as well: the check is read-only,
    # and a command that only plans must not report a value a start would refuse
    # to prepare.
    v1_bootstrap_dir_check_default_leaf "$V1_BOOTSTRAP_DIR_VALUE" "$V1_BOOTSTRAP_DIR_ORIGIN" || return 1
    printf '%s\n' "$V1_BOOTSTRAP_DIR_VALUE"
    return 0
  fi
  canonical="$(v1_bootstrap_dir_canonical_override "$V1_BOOTSTRAP_DIR_VALUE" "$V1_BOOTSTRAP_DIR_ORIGIN")" || return 1
  v1_bootstrap_dir_stat_dir "$canonical" "$V1_BOOTSTRAP_DIR_ORIGIN" || return 1
  # An absent override is created leaf-only, so its parent must already be a
  # directory. Materialise would refuse; validating it here is what makes every
  # command that only plans refuse the same value instead of reporting it as
  # usable and leaving the refusal to a later creation step.
  if [[ ! -e "$canonical" && ! -L "$canonical" && ! -d "$(dirname -- "$canonical")" ]]; then
    v1_bootstrap_dir_reject "it could not be created with mode 0700 (its parent must already exist; missing parents are not created)" "$canonical" "$V1_BOOTSTRAP_DIR_ORIGIN"
    return 1
  fi
  printf '%s\n' "$canonical"
}

# v1_bootstrap_dir_materialize PLANNED creates or tightens the directory the plan
# printed and prints it. PLANNED is the only input: the environment and the env
# file are not read again, so a value that changes between planning and
# materialising cannot select a different directory, origin or preparation rule
# than the one the checks ran against. The rule is derived from PLANNED itself: an
# override can never resolve to the profile default (v1_bootstrap_dir_canonical_override
# refuses that path), so equality with the profile default is exactly the default
# case.
v1_bootstrap_dir_materialize() {
  local planned="$1"
  if [[ "$planned" == "$(v1_bootstrap_dir_profile_default)" ]]; then
    v1_bootstrap_dir_prepare_default "$planned" "the profile default"
    return
  fi
  v1_bootstrap_dir_create_override "$planned" "the operator override this command planned" || return 1
  printf '%s\n' "$planned"
}

# v1_bootstrap_dir_resolve prints the resolved directory and prepares it. It is
# for the two deliberate creators: a start and the secret generator. A reader
# calls v1_bootstrap_dir_plan, which never creates or chmods. The profile default
# keeps the legacy create-and-tighten behaviour; an explicit override is strictly
# validated and refused rather than repaired, so a start may refuse an
# operator-supplied path.
v1_bootstrap_dir_resolve() {
  local planned
  planned="$(v1_bootstrap_dir_plan)" || return 1
  v1_bootstrap_dir_materialize "$planned"
}
