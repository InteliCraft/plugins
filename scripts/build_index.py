"""Build `site/index.json` from the registry entries.

Usage: python scripts/build_index.py [--previous URL_OR_PATH] [--out site]
GITHUB_TOKEN raises the API rate limit.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from registry import GitHubApi, build_index, load_entries, load_verified  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def load_previous(source: str | None) -> dict | None:
    if not source:
        return None
    try:
        if source.startswith("https://"):
            with urllib.request.urlopen(source, timeout=30) as response:
                return json.loads(response.read())
        return json.loads(Path(source).read_text(encoding="utf-8"))
    except Exception as error:  # A missing or broken index only costs downloads.
        print(f"previous index not used: {error}")
        return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--previous")
    parser.add_argument("--out", default="site")
    args = parser.parse_args()
    index = build_index(
        load_entries(ROOT / "plugins"),
        GitHubApi(os.environ.get("GITHUB_TOKEN")),
        load_verified(ROOT / "owners.toml"),
        load_previous(args.previous),
    )
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.json").write_text(json.dumps(index, indent=1) + "\n", encoding="utf-8")
    print(f"{len(index['plugins'])} plugins in {out / 'index.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
