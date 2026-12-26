#!/usr/bin/env python3
"""Compute the next Semantic Version from Conventional Commits since the last tag.

Rules (SemVer 2.0.0, Conventional Commits 1.0.0):
  - header ``type!:` or footer ``BREAKING CHANGE:`` -> major
  - ``feat:``                                       -> minor
  - ``fix:`` / ``perf:``                            -> patch
  - docs / chore / ci / test / refactor / style / build -> no release

No prior ``vX.Y.Z`` tag: the base is 0.0.0, so the first release is
0.1.0 (feat), 0.0.1 (fix) or 1.0.0 (breaking).

Exit status: 0 with the next version on stdout (without the ``v`` prefix),
3 when nothing warrants a release, 2 on error.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys

TAG_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
HEADER_RE = re.compile(
    r"^(?P<type>[A-Za-z]+)(?:\((?P<scope>[^)]*)\))?(?P<breaking>!)?:\s+(?P<subject>.+)$"
)
BREAKING_FOOTER_RE = re.compile(r"^BREAKING[- ]CHANGE:\s*(.+)$", re.MULTILINE)
# Any other type (docs, chore, ci, test, refactor, style, build, non-conventional)
# is ignored: it neither bumps the version nor blocks a bump from another commit.

EXIT_NO_RELEASE = 3


def _git(cwd: str | None, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=False
    )


def latest_tag(cwd: str | None) -> tuple[str | None, tuple[int, int, int]]:
    """Most recent reachable ``vX.Y.Z`` tag by history (not highest semver)."""
    candidates: list[str] = []
    # git describe walks backwards from HEAD, so it returns the tag nearest
    # in history even when an older commit carries a higher version.
    r = _git(cwd, "describe", "--tags", "--abbrev=0", "--match", "v*")
    if r.returncode == 0 and r.stdout.strip():
        candidates.append(r.stdout.strip())
    # Fallback when the nearest tag is not strict SemVer: reachable tags ordered
    # by the tagged COMMIT date (tag-object creatordate can be newer than HEAD).
    t = _git(cwd, "for-each-ref", "--merged=HEAD", "--sort=-committerdate",
             "--format=%(refname:short)", "refs/tags/v*")
    if t.returncode != 0:
        raise SystemExit(f"git for-each-ref failed: {t.stderr.strip()}")
    candidates.extend(t.stdout.splitlines())
    for name in candidates:
        m = TAG_RE.match(name.strip())
        if m:
            return name.strip(), (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return None, (0, 0, 0)


def commits_since(cwd: str | None, tag: str | None) -> list[str]:
    rng = f"{tag}..HEAD" if tag else "HEAD"
    r = _git(cwd, "log", "--no-merges", "--format=%B%x1e", rng)
    if r.returncode != 0:
        raise SystemExit(f"git log failed: {r.stderr.strip()}")
    return [c.strip() for c in r.stdout.split("\x1e") if c.strip()]


_LEVEL_RANK = {"patch": 1, "minor": 2, "major": 3}


def bump_for(messages: list[str]) -> str | None:
    """Return the highest bump across all messages ('major' > 'minor' > 'patch')."""
    level: str | None = None
    for message in messages:
        first = message.splitlines()[0].strip() if message.splitlines() else ""
        m = HEADER_RE.match(first)
        ctype = m.group("type").lower() if m else ""
        if BREAKING_FOOTER_RE.search(message) or (m and m.group("breaking")):
            candidate = "major"
        elif ctype == "feat":
            candidate = "minor"
        elif ctype in ("fix", "perf"):
            candidate = "patch"
        else:
            continue
        if level is None or _LEVEL_RANK[candidate] > _LEVEL_RANK[level]:
            level = candidate
    return level


def next_version(base: tuple[int, int, int], level: str | None) -> str | None:
    if level is None:
        return None
    major, minor, patch = base
    if level == "major":
        return f"{major + 1}.0.0"
    if level == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cwd", default=None, help="git repository (default: cwd)")
    ap.add_argument("--current", action="store_true", help="print the latest tag instead")
    args = ap.parse_args(argv)

    tag, base = latest_tag(args.cwd)
    if args.current:
        print(tag or "")
        return 0

    level = bump_for(commits_since(args.cwd, tag))
    version = next_version(base, level)
    if version is None:
        print(
            f"no release-worthy commits since {tag or 'the initial commit'}",
            file=sys.stderr,
        )
        return EXIT_NO_RELEASE
    print(version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
