"""Fetch an exact main tip over MCP. Only the local CLI activates reviewed code."""
import argparse
import fcntl
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parent
URL = "https://github.com/k0adh/ava-avatar.git"
STAGED = "refs/ava/staged"
PREVIOUS = "refs/ava/previous"


def run(*args, cwd=None, optional=False):
    try:
        p = subprocess.run(args, cwd=cwd or ROOT, capture_output=True, text=True,
                           timeout=45, stdin=subprocess.DEVNULL,
                           env={"PATH": "/usr/bin:/bin", "GIT_TERMINAL_PROMPT": "0",
                                "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
                                "PYTHONDONTWRITEBYTECODE": "1"})
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("Update command unavailable or timed out") from exc
    if p.returncode:
        if optional and p.returncode == 1:
            return None
        op = next((a for a in args[1:] if a not in ("-c", "-m") and "=" not in a), "command")
        raise RuntimeError(f"{Path(args[0]).name} {op} failed ({p.returncode})")
    return p.stdout.strip()


def git(*args, **kwargs):
    return run("git", "-c", "core.hooksPath=/dev/null", *args, **kwargs)


def revision(ref):
    return git("rev-parse", "--verify", "--quiet", ref, optional=True)


def validate(sha):
    if not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("Supply a full lowercase 40-character commit SHA")


@contextmanager
def exclusive():
    with (ROOT / ".git" / "ava-update.lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def status():
    return {"checkout": revision("HEAD"), "staged": revision(STAGED),
            "previous": revision(PREVIOUS), "dirty": bool(git("status", "--porcelain"))}


def stage(sha=None):
    if sha is not None:
        validate(sha)
    with exclusive():
        git("-c", "http.followRedirects=false", "fetch", "--no-tags",
            "--no-recurse-submodules", "--no-write-fetch-head", URL,
            "+refs/heads/main:refs/ava/candidate")
        tip = revision("refs/ava/candidate")
        if not tip:
            raise RuntimeError("Fetch did not produce a main tip")
        if sha is not None and tip != sha:
            raise ValueError("Requested SHA differs from GitHub main. Staging unchanged.")
        sha = tip
        if revision("HEAD") == sha:
            git("update-ref", "-d", STAGED)
            return {"current": sha, "staged": None, "active_files_changed": False}
        git("merge-base", "--is-ancestor", "HEAD", sha)
        git("update-ref", STAGED, sha)
        return {"staged": sha, "active_files_changed": False}


def check_checkout():
    if git("symbolic-ref", "--short", "HEAD") != "main" or status()["dirty"]:
        raise RuntimeError("Requires a clean main checkout")
    if (ROOT / ".head-enabled").exists():
        raise RuntimeError("Remove .head-enabled before changing versions")
    return revision("HEAD")


def apply(sha):
    validate(sha)
    with exclusive():
        old = check_checkout()
        if revision(STAGED) != sha or sha == old:
            raise ValueError("Expected a staged revision different from HEAD")
        git("merge-base", "--is-ancestor", old, sha)
        with tempfile.TemporaryDirectory() as folder:
            git("worktree", "add", "--detach", folder, sha)
            try:
                run(sys.executable, "-m", "unittest", "discover", cwd=folder)
                run(sys.executable, "-c", "from server import server", cwd=folder)
            finally:
                git("worktree", "remove", "--force", folder)
        if check_checkout() != old:
            raise RuntimeError("Checkout changed during tests")
        git("update-ref", PREVIOUS, old)
        git("merge", "--ff-only", sha)
        git("update-ref", "-d", STAGED)
        print("Installed", sha, "Previous", old)


def rollback(sha):
    validate(sha)
    with exclusive():
        current = check_checkout()
        if revision(PREVIOUS) != sha:
            raise ValueError("Use the exact previous SHA")
        git("merge-base", "--is-ancestor", sha, current)
        git("switch", "--detach", sha)
        print("Restored detached checkout", sha)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["apply", "rollback"])
    parser.add_argument("sha")
    args = parser.parse_args()
    if args.action == "apply":
        apply(args.sha)
    else:
        rollback(args.sha)
