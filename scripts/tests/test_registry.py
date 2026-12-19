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


CODE_FREE_MANIFEST = """\
id = "lang"
name = "Lang"
version = "1.0.0"
api = "0.3"

[grammars.xml]
repository = "https://github.com/tree-sitter-grammars/tree-sitter-xml"
rev = "4b64dd3a03ec002258d6268d712fd93716d6ab57"
path = "xml"

[[languages]]
id = "xml"
name = "XML"
grammar = "xml"
files = ["*.xml"]
queries = "languages/xml"

[[themes]]
path = "themes/dusk.theme.json"

[[color-schemes]]
path = "themes/Dusk.icls"

[[keymaps]]
path = "keymaps/Mine.xml"
"""

# What the publish action records next to a grammar it built.
GRAMMAR_INFO = """\
license = "MIT"
path = "xml"
repository = "https://github.com/tree-sitter-grammars/tree-sitter-xml"
rev = "4b64dd3a03ec002258d6268d712fd93716d6ab57"
toolchain = "wasi-sdk-35.0"
"""


def code_free_package(files, extra="") -> bytes:
    """A package without a component: the manifest and `files`."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("plugin.toml", CODE_FREE_MANIFEST + extra)
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def package(version="1.0.0", api="0.1", extra="", files=None, component=True) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "plugin.toml", MANIFEST.format(version=version, api=api, extra=extra)
        )
        if component:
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
        self.assertTrue(api_compatible("0.3"))
        self.assertFalse(api_compatible("0.4"))
        self.assertFalse(api_compatible("1.0"))

    def test_network_and_mismatches_are_rejected(self):
        base = {"id": "hello", "version": "1.0.0", "name": "H", "component": "c", "api": "0.1"}
        self.assertEqual(
            check_manifest(base, "hello", "1.0.0"),
            {"editor": "none", "process": False, "process_rules": [], "download": [], "fs": []},
        )
        with self.assertRaises(RegistryError):
            check_manifest({**base, "capabilities": {"network": True}}, "hello", "1.0.0")
        with self.assertRaises(RegistryError):
            check_manifest(base, "hello", "1.0.1")
        with self.assertRaises(RegistryError):
            check_manifest(base, "other", "1.0.0")

    def test_process_and_download_rules(self):
        base = {"id": "hello", "version": "1.0.0", "name": "H", "component": "c", "api": "0.3"}

        def capabilities(table, api="0.3"):
            return check_manifest({**base, "api": api, "capabilities": table}, "hello", "1.0.0")

        # `process = true` is one rule that allows anything, on every API.
        found = capabilities({"process": True}, api="0.2")
        self.assertTrue(found["process"])
        self.assertEqual(found["process_rules"], [{"command": "*", "args": ["**"]}])

        found = capabilities(
            {
                "process": [
                    {"command": "rust-analyzer"},
                    {"command": "$data/bin/*", "args": ["--version"]},
                ],
                "download": [
                    {"host": "github.com", "path": "/rust-lang/rust-analyzer/releases/**"},
                    {"host": "example.com"},
                ],
                "fs": [{"root": "plugin", "access": "read"}],
            }
        )
        self.assertTrue(found["process"])
        self.assertEqual(
            found["process_rules"],
            [
                {"command": "rust-analyzer", "args": ["**"]},
                {"command": "$data/bin/*", "args": ["--version"]},
            ],
        )
        self.assertEqual(
            found["download"],
            [
                {"host": "github.com", "path": "/rust-lang/rust-analyzer/releases/**"},
                {"host": "example.com", "path": "/**"},
            ],
        )
        self.assertEqual(found["fs"], [{"root": "plugin", "access": "read"}])

        for table, api in [
            ({"process": [{"command": "git"}]}, "0.2"),
            ({"download": [{"host": "github.com"}]}, "0.2"),
            ({"process": [{"command": ""}]}, "0.3"),
            ({"process": [{"command": "git", "args": "status"}]}, "0.3"),
            ({"process": [{"command": "git", "cwd": "/"}]}, "0.3"),
            ({"process": "yes"}, "0.3"),
            ({"download": [{"host": "https://github.com"}]}, "0.3"),
            ({"download": [{"host": "github.com", "path": "releases"}]}, "0.3"),
            ({"fs": [{"root": "plugin", "access": "read-write"}]}, "0.3"),
        ]:
            with self.subTest(table=table, api=api), self.assertRaises(RegistryError):
                capabilities(table, api)

    def test_a_plugin_without_code_needs_api_0_3_and_declarations(self):
        base = {"id": "hello", "version": "1.0.0", "name": "H", "api": "0.3"}
        themes = [{"path": "themes/a.theme.json"}]
        check_manifest({**base, "themes": themes}, "hello", "1.0.0")
        with self.assertRaisesRegex(RegistryError, "declares no"):
            check_manifest(base, "hello", "1.0.0")
        with self.assertRaisesRegex(RegistryError, "API 0.3"):
            check_manifest({**base, "api": "0.2", "themes": themes}, "hello", "1.0.0")
        with self.assertRaisesRegex(RegistryError, "component"):
            check_manifest({**base, "api": "0.2"}, "hello", "1.0.0")

    def test_declared_files_must_be_in_the_package(self):
        files = {
            "themes/dusk.theme.json": "{}",
            "themes/Dusk.icls": "<scheme/>",
            "keymaps/Mine.xml": "<keymap/>",
            "languages/xml/highlights.scm": "(Name) @tag",
            "grammars/xml.wasm": b"\0asm",
            "grammars/xml.toml": GRAMMAR_INFO,
        }
        found = read_package(code_free_package(files), "lang", "1.0.0")
        self.assertEqual(
            found.grammars,
            [
                {
                    "name": "xml",
                    "repository": "https://github.com/tree-sitter-grammars/tree-sitter-xml",
                    "rev": "4b64dd3a03ec002258d6268d712fd93716d6ab57",
                    "path": "xml",
                    "license": "MIT",
                }
            ],
        )
        for missing in files:
            if missing == "grammars/xml.toml":
                continue
            rest = {name: data for name, data in files.items() if name != missing}
            with self.subTest(missing=missing), self.assertRaises(RegistryError) as raised:
                read_package(code_free_package(rest), "lang", "1.0.0")
            self.assertIn(missing.rsplit("/", 1)[0], str(raised.exception))

        # Packed without the publish action: the licence is unknown.
        rest = {name: data for name, data in files.items() if name != "grammars/xml.toml"}
        found = read_package(code_free_package(rest), "lang", "1.0.0")
        self.assertIsNone(found.grammars[0]["license"])
        # Built from something else than the manifest declares.
        other = {**files, "grammars/xml.toml": GRAMMAR_INFO.replace("4b64", "0000")}
        with self.assertRaisesRegex(RegistryError, "another source"):
            read_package(code_free_package(other), "lang", "1.0.0")
        # A declared path cannot leave the package.
        with self.assertRaisesRegex(RegistryError, "relative path"):
            read_package(
                code_free_package(files, extra='[[keymaps]]\npath = "../up.xml"\n'),
                "lang",
                "1.0.0",
            )

    def test_packages_must_hold_their_component_and_safe_paths(self):
        read_package(package(), "hello", "1.0.0")
        with self.assertRaisesRegex(RegistryError, "component"):
            read_package(package(component=False), "hello", "1.0.0")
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
            {
                "editor": "read",
                # Kept for clients from before the rules.
                "process": True,
                "process_rules": [{"command": "*", "args": ["**"]}],
                "download": [],
                "fs": [{"root": "project", "access": "read"}],
            },
        )
        self.assertEqual(stable["grammars"], [])
        self.assertTrue(any("9.9.9" in line for line in logs), logs)

    def test_known_assets_are_not_downloaded_again(self):
        first, _ = self.build()
        self.github.downloads.clear()
        second, _ = self.build(previous=first)
        self.assertEqual(self.github.downloads, ["bad"])
        self.assertEqual(first["plugins"], second["plugins"])

    def test_records_from_before_grammars_are_read_again(self):
        first, _ = self.build()
        for version in first["plugins"][0]["versions"]:
            del version["grammars"]
            del version["capabilities"]["process_rules"]
        self.github.downloads.clear()
        second, _ = self.build(previous=first)
        self.assertEqual(sorted(self.github.downloads), ["bad", "u1", "u2", "u3"])
        self.assertIn("grammars", second["plugins"][0]["versions"][0])

    def test_a_plugin_without_code_is_indexed_with_its_grammars(self):
        asset = code_free_package(
            {
                "themes/dusk.theme.json": "{}",
                "themes/Dusk.icls": "<scheme/>",
                "keymaps/Mine.xml": "<keymap/>",
                "languages/xml/highlights.scm": "(Name) @tag",
                "grammars/xml.wasm": b"\0asm",
                "grammars/xml.toml": GRAMMAR_INFO,
            }
        )
        github = FakeGitHub([release("v1.0.0", 1, "lang", "lang-1.0.0.zip")], {"lang": asset, "u2": b""})
        index = build_index(
            [Entry("lang", "jane/lang", ())], github, set(), None, log=lambda line: None
        )
        version = index["plugins"][0]["versions"][0]
        self.assertEqual(version["api"], "0.3")
        self.assertEqual(version["grammars"][0]["license"], "MIT")
        self.assertEqual(version["grammars"][0]["rev"], "4b64dd3a03ec002258d6268d712fd93716d6ab57")
        self.assertFalse(version["capabilities"]["process"])

    def test_a_plugin_without_releases_is_left_out(self):
        self.github._releases = []
        index, logs = self.build()
        self.assertEqual(index["plugins"], [])
        self.assertTrue(logs)


if __name__ == "__main__":
    unittest.main()
