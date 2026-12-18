"""Check the registry entries a pull request adds or changes.

Usage: python scripts/validate_entries.py --author LOGIN [ENTRY.toml ...]

Every entry must parse, name an existing public repository, and have at
least one release whose asset passes the index checks. The pull request's
author must own the repository; anything else is left for a maintainer
(exit code 2 with an explanation, which the workflow turns into a label).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from registry import Entry, GitHubApi, RegistryError, build_entry  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--author", required=True)
    parser.add_argument("entries", nargs="*")
    args = parser.parse_args()
    github = GitHubApi(os.environ.get("GITHUB_TOKEN"))
    failed = False
    needs_review = False
    for name in args.entries:
        path = Path(name)
        if not path.exists():
            print(f"{path.name}: removed")
            continue
        try:
            entry = Entry.load(path)
            problems: list[str] = []
            record = build_entry(entry, github, set(), None, problems.append)
            for problem in problems:
                print(f"  {problem}")
            if record is None:
                raise RegistryError("no release could be indexed")
            print(f"{entry.id}: ok, {len(record['versions'])} version(s)")
            if entry.owner.lower() != args.author.lower():
                print(
                    f"{entry.id}: {args.author} does not own {entry.repo}; "
                    "a maintainer must confirm the submission"
                )
                needs_review = True
        except RegistryError as error:
            print(f"{path.name}: {error}")
            failed = True
    if failed:
        return 1
    return 2 if needs_review else 0


if __name__ == "__main__":
    sys.exit(main())
