"""Tests of entry validation and index generation against a fake GitHub."""

from __future__ import annotations

import hashlib
import io
import sys
import unittest
import zipfile
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from registry import (  # noqa: E402
    Entry,
    RegistryError,
    api_compatible,
    build_index,
    check_manifest,
    read_package,
    release_version,
)

MANIFEST = """\
id = "hello"
name = "Hello"
version = "{version}"
description = "Says hello."
component = "plugin.wasm"
api = "{api}"

[capabilities]
editor = "read"
{extra}
"""


def package(version="1.0.0", api="0.1", extra="", files=None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "plugin.toml", MANIFEST.format(version=version, api=api, extra=extra)
        )
        archive.writestr("plugin.wasm", b"\0asm")
        archive.writestr("README.md", "# Hello\n")
        for name, data in (files or {}).items():
            archive.writestr(name, data)
    return buffer.getvalue()


class FakeGitHub:
    def __init__(self, releases, assets, stars=7):
        self._releases = releases
        self._assets = assets
        self.stars = stars
        self.downloads: list[str] = []

    def repo(self, repo):
        return {
            "stargazers_count": self.stars,
            "html_url": f"https://github.com/{repo}",
            "description": "repo description",
            "homepage": "",
        }

    def releases(self, repo):
        return self._releases

    def download(self, url):
        self.downloads.append(url)
        return self._assets[url]

    def attested(self, repo, sha256):
        return sha256 == hashlib.sha256(self._assets["u2"]).hexdigest()


def release(tag, asset_id, url, name, prerelease=False, downloads=3):
    return {
        "tag_name": tag,
        "draft": False,
        "prerelease": prerelease,
        "published_at": f"2026-12-0{asset_id}T00:00:00Z",
        "assets": [
            {
                "id": asset_id,
                "name": name,
                "browser_download_url": url,
                "download_count": downloads,
                "updated_at": "t",
            }
        ],
    }


class EntryTests(unittest.TestCase):
    def test_a_valid_entry_parses(self):
        entry = Entry.parse({"id": "hello", "repo": "jane/hello", "tags": ["demo"]}, "hello")
        self.assertEqual(entry.owner, "jane")

    def test_bad_entries_are_rejected(self):
        for data, stem in [
            ({"id": "Hello", "repo": "a/b"}, "Hello"),
            ({"id": "hello", "repo": "a/b"}, "other"),
            ({"id": "hello", "repo": "not a repo"}, "hello"),
            ({"id": "hello", "repo": "a/b", "tags": ["UPPER"]}, "hello"),
            ({"id": "hello", "repo": "a/b", "extra": 1}, "hello"),
        ]:
            with self.subTest(data=data), self.assertRaises(RegistryError):
                Entry.parse(data, stem)


class ManifestTests(unittest.TestCase):
    def test_api_compatibility_matches_the_host(self):
        self.assertTrue(api_compatible("0.1"))
        self.assertTrue(api_compatible("0.2"))
        self.assertTrue(api_compatible("0.0"))
        self.assertFalse(api_compatible("0.3"))
        self.assertFalse(api_compatible("1.0"))

    def test_network_and_mismatches_are_rejected(self):
        base = {"id": "hello", "version": "1.0.0", "name": "H", "component": "c", "api": "0.1"}
        self.assertEqual(
            check_manifest(base, "hello", "1.0.0"),
            {"editor": "none", "process": False, "fs": []},
        )
        with self.assertRaises(RegistryError):
            check_manifest({**base, "capabilities": {"network": True}}, "hello", "1.0.0")
        with self.assertRaises(RegistryError):
            check_manifest(base, "hello", "1.0.1")
        with self.assertRaises(RegistryError):
            check_manifest(base, "other", "1.0.0")

    def test_packages_must_hold_their_component_and_safe_paths(self):
        read_package(package(), "hello", "1.0.0")
        with self.assertRaises(RegistryError):
            read_package(package(files={"../evil": "x"}), "hello", "1.0.0")
        with self.assertRaises(RegistryError):
            read_package(b"not a zip", "hello", "1.0.0")

    def test_release_tags(self):
        self.assertEqual(release_version("v1.2.3"), "1.2.3")
        self.assertEqual(release_version("hello-v1.2.3-beta.1"), "1.2.3-beta.1")
        self.assertEqual(release_version("1.0.0"), "1.0.0")
        self.assertIsNone(release_version("nightly"))


class IndexTests(unittest.TestCase):
    def setUp(self):
        self.assets = {
            "u1": package("1.0.0"),
            "u2": package("1.1.0", extra='process = true\n[[capabilities.fs]]\nroot = "project"'),
            "u3": package("2.0.0-beta.1"),
            "bad": package("9.9.9", api="0.9"),
        }
        self.github = FakeGitHub(
            [
                release("v2.0.0-beta.1", 3, "u3", "hello-2.0.0-beta.1.zip", prerelease=True),
                release("v1.1.0", 2, "u2", "hello-1.1.0.zip"),
                release("v1.0.0", 1, "u1", "hello-1.0.0.zip"),
                release("v9.9.9", 4, "bad", "hello-9.9.9.zip"),
                release("v0.0.1", 5, "none", "other-name.zip"),
            ],
            self.assets,
        )
        self.entry = Entry("hello", "jane/hello", ("demo",))

    def build(self, previous=None):
        logs: list[str] = []
        index = build_index(
            [self.entry],
            self.github,
            {"jane"},
            previous,
            now=datetime(2026, 12, 18, tzinfo=UTC),
            log=logs.append,
        )
        return index, logs

    def test_the_index_lists_versions_newest_first(self):
        index, logs = self.build()
        self.assertEqual(index["schema"], 1)
        self.assertEqual(index["generated"], "2026-12-18T00:00:00Z")
        plugin = index["plugins"][0]
        self.assertEqual(
            [v["version"] for v in plugin["versions"]], ["2.0.0-beta.1", "1.1.0", "1.0.0"]
        )
        # The newest stable release describes the plugin.
        self.assertEqual(plugin["updated"], "2026-12-02T00:00:00Z")
        self.assertTrue(plugin["verified"])
        self.assertEqual(plugin["stars"], 7)
        self.assertEqual(plugin["downloads"], 12)
        self.assertEqual(plugin["readme"], "# Hello\n")
        stable = plugin["versions"][1]
        self.assertEqual(stable["sha256"], hashlib.sha256(self.assets["u2"]).hexdigest())
        self.assertEqual(stable["size"], len(self.assets["u2"]))
        self.assertTrue(stable["attested"])
        self.assertFalse(plugin["versions"][2]["attested"])
        self.assertEqual(
            stable["capabilities"],
            {"editor": "read", "process": True, "fs": [{"root": "project", "access": "read"}]},
        )
        self.assertTrue(any("9.9.9" in line for line in logs), logs)

    def test_known_assets_are_not_downloaded_again(self):
        first, _ = self.build()
        self.github.downloads.clear()
        second, _ = self.build(previous=first)
        self.assertEqual(self.github.downloads, ["bad"])
        self.assertEqual(first["plugins"], second["plugins"])

    def test_a_plugin_without_releases_is_left_out(self):
        self.github._releases = []
        index, logs = self.build()
        self.assertEqual(index["plugins"], [])
        self.assertTrue(logs)


if __name__ == "__main__":
    unittest.main()
