#!/usr/bin/env bash
# Project-scoped advisory lock for the C2b journey.
#
# Two `make v1-journey` runs for the same Compose project can both observe "no
# containers", both start a stack, and the first to finish tears down the
# second's. The lock serialises the whole journey, not one phase: it is taken
# before the first inspect that can touch the project and is held (by the open
# file descriptor) until the process exits, which covers teardown and the final
# evidence write.
#
# Properties this file guarantees, and why each one matters:
#
#   * The lock lives under the journey's canonical per-user state root, in a
#     directory this user owns at mode 0700. A per-run temporary directory would
#     defeat the purpose: two runs have different ones.
#   * The file name is a digest of the resolved project name. Project text is
#     never used as a path component, so a project name cannot escape the
#     directory or collide with another name after sanitising.
#   * The parent directory is proved before the file is created: canonical path,
#     a real directory (not a link), owned by the effective uid, mode 0700. A
#     directory somebody else can write is refused rather than tightened.
#   * The file itself is refused when it is a symlink, and it is opened without
#     `-L`-following fallbacks; it ends up a regular file owned by this user at
#     mode 0600. `O_NOFOLLOW` semantics are emulated with a pre-check plus a
#     post-open `stat`, because bash redirection has no O_NOFOLLOW.
#   * `flock -n` is advisory and non-blocking: a second run for the same project
#     fails immediately and clearly instead of waiting or half-starting.
#   * The file is never unlinked. Removing it while another process holds it
#     would let a third process create a new inode and lock that instead, so two
#     runs would hold "the same" lock on different files. `flock` is released by
#     the kernel when the process exits, so no stale-lock cleanup is needed or
#     invented.
#
# Failure is always closed: a missing `flock`, an unusable directory, or an
# unprovable file leaves the caller without a lock and it must not touch the
# stack.

# journey_lock_dir_ok PATH proves a directory may hold the lock file.
journey_lock_dir_ok() {
  local path="$1" owner mode
  [[ "$path" == /* ]] || return 1
  [[ -d "$path" && ! -L "$path" ]] || return 1
  [[ "$(realpath -m -- "$path" 2>/dev/null)" == "$path" ]] || return 1
  owner="$(stat -c %u -- "$path" 2>/dev/null)" || return 1
  mode="$(stat -c %a -- "$path" 2>/dev/null)" || return 1
  [[ "$owner" == "$EUID" ]] || return 1
  [[ "$mode" == "700" ]] || return 1
}

# journey_lock_acquire STATE_ROOT PROJECT sets JOURNEY_LOCK_FD on success and
# holds the lock until the process exits. It prints a reason and returns non-zero
# on every failure path.
journey_lock_acquire() {
  local state_root="$1" project="$2"
  local dir name path fd owner mode

  if [[ -z "$state_root" || -z "$project" ]]; then
    echo 'cannot take the journey lock: a state root and a project name are required' >&2
    return 2
  fi
  command -v flock >/dev/null 2>&1 || {
    echo 'cannot take the journey lock: flock (util-linux) is required to serialise runs for one project' >&2
    return 2
  }

  dir="$state_root/ibex/journey-locks"
  # Create the directory if it is absent, then prove it either way. A directory
  # that already exists is never tightened: it is refused unless it is already
  # this user's private directory.
  if [[ ! -e "$dir" && ! -L "$dir" ]]; then
    mkdir -p -- "$dir" 2>/dev/null || {
      echo "cannot take the journey lock: cannot create $dir" >&2
      return 2
    }
    chmod 0700 -- "$dir" 2>/dev/null || {
      echo "cannot take the journey lock: cannot restrict $dir to 0700" >&2
      return 2
    }
  fi
  journey_lock_dir_ok "$dir" || {
    echo "cannot take the journey lock: $dir is not a private directory owned by this user (needs a real directory, not a link, owned by uid $EUID, mode 0700)" >&2
    return 2
  }

  # A digest, never the project text: a project name is caller-supplied and must
  # not be able to name a path.
  name="$(printf '%s' "$project" | sha256sum | cut -c1-32)"
  [[ -n "$name" ]] || {
    echo 'cannot take the journey lock: could not derive a lock name' >&2
    return 2
  }
  path="$dir/$name.lock"

  if [[ -L "$path" ]]; then
    echo "cannot take the journey lock: $path is a symbolic link; a lock file must be a regular file" >&2
    return 2
  fi
  if [[ -e "$path" ]]; then
    [[ -f "$path" ]] || {
      echo "cannot take the journey lock: $path exists and is not a regular file" >&2
      return 2
    }
    owner="$(stat -c %u -- "$path" 2>/dev/null)" || owner="?"
    mode="$(stat -c %a -- "$path" 2>/dev/null)" || mode="?"
    if [[ "$owner" != "$EUID" || "$mode" != "600" ]]; then
      echo "cannot take the journey lock: $path is not a private file owned by this user (uid $owner, mode $mode; expected $EUID, 600)" >&2
      return 2
    fi
  fi

  # `exec` without `:` keeps the descriptor open in this shell, which is what
  # holds the lock. The file is created 0600 through the umask of the caller; the
  # open is followed by a proof because bash cannot pass O_NOFOLLOW.
  umask 077
  if ! exec {fd}>"$path"; then
    echo "cannot take the journey lock: cannot open $path" >&2
    return 2
  fi
  if [[ -L "$path" || ! -f "$path" ]] \
    || [[ "$(stat -c %u -- "$path" 2>/dev/null)" != "$EUID" ]] \
    || [[ "$(stat -c %a -- "$path" 2>/dev/null)" != "600" ]]; then
    exec {fd}>&-
    echo "cannot take the journey lock: $path was not a plain 0600 file owned by this user after opening" >&2
    return 2
  fi

  if ! flock -n "$fd"; then
    exec {fd}>&-
    echo "another v1-journey run is already acting on project '$project' (lock $path); refusing to touch the stack" >&2
    return 1
  fi

  JOURNEY_LOCK_FD="$fd"
  JOURNEY_LOCK_PATH="$path"
  # The descriptor is held open on purpose: the kernel releases the lock when the
  # process exits, which is what makes teardown and the evidence write covered
  # without a cleanup step. Naming it here keeps that intent visible.
  : "$JOURNEY_LOCK_FD"
  : "$JOURNEY_LOCK_PATH"
  return 0
}
