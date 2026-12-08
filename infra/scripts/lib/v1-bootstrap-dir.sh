# shellcheck shell=bash
# v1-bootstrap-dir.sh — one resolver for the v1 bootstrap bind directory.
#
# The Compose file mounts ${IBEX_V1_BOOTSTRAP_DIR:-./bootstrap} at /run/ibex, and
# the bootstrap one-shot writes /run/ibex/bootstrap.pat there. dev-tool's Compose
# guard and PAT reader, gen-v1-secrets.sh, and the integrated journey all call
# v1_bootstrap_dir_resolve, so the mount source and the reader cannot resolve to
# different directories.
#
# An empty IBEX_V1_BOOTSTRAP_DIR is the ordinary profile: the directory next to
# the Compose file. An override is accepted only when it is a canonical absolute
# path inside a directory this user owns (HOME, XDG_STATE_HOME, XDG_RUNTIME_DIR
# or TMPDIR). The profile's own bootstrap directory is reserved for the ordinary
# profile, so a journey must use its own directory and can never write a profile
# PAT.
#
# The resolver creates the directory with mode 0700 and re-checks owner and mode
# before printing the path.

: "${V1_BOOTSTRAP_LIB_ROOT:=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)}"

v1_bootstrap_dir_profile_default() {
  printf '%s\n' "$V1_BOOTSTRAP_LIB_ROOT/infra/compose/v1-single-node/bootstrap"
}

v1_bootstrap_dir_reject() {
  printf 'IBEX_V1_BOOTSTRAP_DIR=%q is not usable: %s\n' "$1" "$2" >&2
}

# v1_bootstrap_dir_has_symlink PATH returns 0 when any component of PATH is a
# symbolic link, including a missing tail (missing components are not links).
v1_bootstrap_dir_has_symlink() {
  local path="$1" prefix="" part
  local -a parts
  IFS='/' read -r -a parts <<<"$path"
  for part in "${parts[@]}"; do
    [[ -n "$part" ]] || continue
    prefix="$prefix/$part"
    [[ -L "$prefix" ]] && return 0
  done
  return 1
}

v1_bootstrap_dir_resolve() {
  local profile_default original requested normalized resolved root
  local -a roots=()
  profile_default="$(v1_bootstrap_dir_profile_default)"
  requested="${IBEX_V1_BOOTSTRAP_DIR:-}"

  if [[ -z "$requested" ]]; then
    resolved="$profile_default"
  else
    original="$requested"
    if [[ "$requested" != /* ]]; then
      v1_bootstrap_dir_reject "$original" "must be an absolute path"
      return 1
    fi
    # Pin the match to the C locale: under a UTF-8 locale the ranges in
    # [A-Za-z0-9._/-] are collation-aware and admit non-ASCII bytes, so a path
    # like 'uni-é' would pass a check the message describes as ASCII-only.
    # LC_ALL=C makes each bracket range mean exactly the bytes written here.
    if ! ( LC_ALL=C; [[ "$requested" =~ ^/[A-Za-z0-9._/-]+$ ]] ); then
      v1_bootstrap_dir_reject "$original" "may contain only ASCII letters, digits, '.', '_', '/' and '-' (no spaces, ':', ',', or non-ASCII characters)"
      return 1
    fi
    if [[ "$requested" == *"//"* ]]; then
      v1_bootstrap_dir_reject "$original" "must not contain '//'"
      return 1
    fi
    if [[ "$requested" == *".."* ]]; then
      v1_bootstrap_dir_reject "$original" "must not contain '..'"
      return 1
    fi

    normalized="$requested"
    while [[ "$normalized" == */ && "$normalized" != "/" ]]; do
      normalized="${normalized%/}"
    done
    if v1_bootstrap_dir_has_symlink "$normalized"; then
      v1_bootstrap_dir_reject "$original" "must not contain a symbolic link"
      return 1
    fi
    if ! resolved="$(realpath -m -- "$normalized" 2>/dev/null)"; then
      v1_bootstrap_dir_reject "$original" "cannot be canonicalised"
      return 1
    fi
    if [[ "$resolved" != "$normalized" ]]; then
      v1_bootstrap_dir_reject "$original" "must already be canonical (realpath -m must equal the path; '.', '..' and symlinks are refused)"
      return 1
    fi

    if [[ "$resolved" == "/" ]]; then
      v1_bootstrap_dir_reject "$original" "must not be the filesystem root"
      return 1
    fi
    if [[ -n "${HOME:-}" && "$resolved" == "$HOME" ]]; then
      v1_bootstrap_dir_reject "$original" "must not be HOME itself"
      return 1
    fi
    case "$resolved/" in
      "$profile_default/"*)
        v1_bootstrap_dir_reject "$original" "must not be inside the profile bootstrap directory ($profile_default)"
        return 1
        ;;
    esac

    [[ -n "${HOME:-}" ]] && roots+=("$HOME")
    [[ -n "${XDG_STATE_HOME:-}" ]] && roots+=("$XDG_STATE_HOME")
    [[ -n "${XDG_RUNTIME_DIR:-}" ]] && roots+=("$XDG_RUNTIME_DIR")
    [[ -n "${TMPDIR:-}" ]] && roots+=("$TMPDIR")
    local permitted=0
    for root in "${roots[@]}"; do
      [[ "$root" == /* ]] || continue
      root="${root%/}"
      [[ -n "$root" ]] || continue
      if [[ "$resolved" == "$root"/* ]]; then
        permitted=1
        break
      fi
    done
    if (( permitted == 0 )); then
      v1_bootstrap_dir_reject "$original" "must be inside HOME, XDG_STATE_HOME, XDG_RUNTIME_DIR or TMPDIR"
      return 1
    fi
  fi

  if ! install -d -m 0700 -- "$resolved"; then
    printf 'IBEX_V1_BOOTSTRAP_DIR=%q could not be created with mode 0700\n' "$resolved" >&2
    return 1
  fi
  local owner mode
  if ! owner="$(stat -c %u -- "$resolved" 2>/dev/null)"; then
    printf 'IBEX_V1_BOOTSTRAP_DIR=%q cannot be inspected\n' "$resolved" >&2
    return 1
  fi
  if ! mode="$(stat -c %a -- "$resolved" 2>/dev/null)"; then
    printf 'IBEX_V1_BOOTSTRAP_DIR=%q cannot be inspected\n' "$resolved" >&2
    return 1
  fi
  if [[ "$owner" != "$EUID" ]]; then
    v1_bootstrap_dir_reject "$resolved" "is owned by uid $owner, not $EUID"
    return 1
  fi
  if [[ "$mode" != "700" ]]; then
    v1_bootstrap_dir_reject "$resolved" "has mode $mode, expected 700"
    return 1
  fi
  printf '%s\n' "$resolved"
}
