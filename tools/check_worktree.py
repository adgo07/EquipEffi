"""Check the EquipEffi working tree before a formal task (or an existing CI checkout)."""

import argparse
import os
import re
import subprocess
import sys
from urllib.parse import urlsplit


REPOSITORY = "adgo07/EquipEffi"
DEFAULT_BRANCH = "master"


def canonical_origin(url):
    if url.startswith("git@github.com:"):
        path = url.removeprefix("git@github.com:")
    else:
        try:
            parts = urlsplit(url)
            if (parts.scheme not in {"https", "ssh"} or parts.hostname != "github.com"
                    or parts.port not in {None, 443 if parts.scheme == "https" else 22}
                    or parts.query or parts.fragment):
                return False
        except ValueError:
            return False
        path = parts.path.removeprefix("/")
    return path.rstrip("/").removesuffix(".git").casefold() == REPOSITORY.casefold()


def git(*args, optional=False):
    result = subprocess.run(
        ["git", *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    if result.returncode:
        if optional and result.returncode == 1:
            return None
        # Git diagnostics may contain credentials from the remote URL or transport.
        raise RuntimeError(f"git {args[0]} failed (exit {result.returncode})")
    return result.stdout.rstrip("\r\n")


def preflight(checkout=False):
    root = git("rev-parse", "--show-toplevel")
    if not canonical_origin(git("remote", "get-url", "origin")):
        raise RuntimeError(f"origin must identify github.com/{REPOSITORY}")
    branch = git("branch", "--show-current")
    head = git("rev-parse", "HEAD")
    changes = git("status", "--short")
    if checkout:
        default = os.environ.get("CHECKOUT_DEFAULT_BRANCH")
        if not default:
            ref = git("symbolic-ref", "--short", "refs/remotes/origin/HEAD")
            default = ref.removeprefix("origin/")
    else:
        git("fetch", "origin")
        advertised = git("ls-remote", "--symref", "origin", "HEAD")
        match = re.search(r"^ref: refs/heads/(.+)\tHEAD$", advertised, re.MULTILINE)
        default = match.group(1) if match else None
    if default != DEFAULT_BRANCH:
        raise RuntimeError(f"expected origin default branch {DEFAULT_BRANCH}")
    remote = git("rev-parse", "--verify", f"refs/remotes/origin/{default}")
    local = git("show-ref", "--verify", "--quiet", f"refs/heads/{default}", optional=True)
    local_head = git("rev-parse", f"refs/heads/{default}") if local is not None else None
    print(f"root={root}\norigin=github.com/{REPOSITORY}\nbranch={branch or '(detached)'}\nHEAD={head}")
    print(f"worktree={'modified' if changes else 'clean'}\norigin/{default}={remote}")
    print(f"{default}={local_head or '(no local branch)'}")
    if local_head is not None:
        print(f"default_branch_synced={local_head == remote}")
    print("source=" + ("existing checkout" if checkout else "fetched origin"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", action="store_true", help="inspect existing refs without network access")
    try:
        preflight(parser.parse_args().checkout)
    except (RuntimeError, OSError) as exc:
        sys.exit(f"BLOCKED: {exc}")
