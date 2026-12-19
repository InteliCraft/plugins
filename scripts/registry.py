"""The Intelicraft plugin registry: entry validation and index generation.

Entries live in `plugins/<id>.toml`. Each names the GitHub repository whose
releases carry the plugin as a `<id>-<version>.zip` asset holding
`plugin.toml`, the component it names (a plugin without code has none), the
files and grammars the manifest declares, and optionally `README.md` and
`icon.svg`. `build_index` turns the entries into `index.json`, which the
Intelicraft marketplace client reads.

Only the standard library is used, so the workflows need no installs.
"""

from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import re
import tomllib
import urllib.error
import urllib.request
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Protocol

INDEX_SCHEMA = 1
# The plugin API versions the current Intelicraft host accepts (major.minor).
HOST_API = (0, 3)
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
REPO_PATTERN = re.compile(r"^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$")
VERSION_PATTERN = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
MAX_README_BYTES = 256 * 1024
MAX_ICON_BYTES = 64 * 1024


class RegistryError(Exception):
    """An entry or a release that cannot go into the index."""


@dataclasses.dataclass(frozen=True)
class Entry:
    id: str
    repo: str
    tags: tuple[str, ...]

    @staticmethod
    def load(path: Path) -> "Entry":
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as error:
            raise RegistryError(f"{path.name}: {error}") from error
        return Entry.parse(data, path.stem)

    @staticmethod
    def parse(data: dict[str, Any], stem: str) -> "Entry":
        unknown = set(data) - {"id", "repo", "tags"}
        if unknown:
            raise RegistryError(f"{stem}: unknown keys {sorted(unknown)}")
        plugin_id = data.get("id")
        if not isinstance(plugin_id, str) or not ID_PATTERN.match(plugin_id):
            raise RegistryError(f"{stem}: `id` must match {ID_PATTERN.pattern}")
        if plugin_id != stem:
            raise RegistryError(f"{stem}: the file must be named {plugin_id}.toml")
        repo = data.get("repo")
        if not isinstance(repo, str) or not REPO_PATTERN.match(repo):
            raise RegistryError(f"{stem}: `repo` must be `owner/name`")
        tags = data.get("tags", [])
        if not isinstance(tags, list) or not all(
            isinstance(tag, str) and re.match(r"^[a-z0-9-]{1,32}$", tag) for tag in tags
        ):
            raise RegistryError(f"{stem}: `tags` must be short lowercase words")
        if len(tags) > 8:
            raise RegistryError(f"{stem}: at most 8 tags")
        return Entry(plugin_id, repo, tuple(tags))

    @property
    def owner(self) -> str:
        return self.repo.split("/", 1)[0]


def api_compatible(api: str) -> bool:
    """The host accepts the same major version and a minor not newer than its own."""
    match = re.match(r"^(\d+)\.(\d+)(?:\.(\d+))?$", api)
    if not match:
        return False
    major, minor = int(match[1]), int(match[2])
    return major == HOST_API[0] and minor <= HOST_API[1]


# The tables of a manifest that contribute without code (API 0.3).
DECLARATIVE_TABLES = ("grammars", "languages", "themes", "color-schemes", "keymaps", "actions")
GRAMMAR_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
REV_PATTERN = re.compile(r"^[0-9a-fA-F]{40}$")
HOST_NAME_PATTERN = re.compile(r"^[A-Za-z0-9.-]+$")
ANY_PROCESS = {"command": "*", "args": ["**"]}


def _api(manifest: dict[str, Any]) -> tuple[int, int]:
    match = re.match(r"^(\d+)\.(\d+)", manifest["api"])
    return int(match[1]), int(match[2])


def _process_rules(process: Any, v03: bool) -> list[dict[str, Any]]:
    """`process = true` (any process) or `[[capabilities.process]]` rules."""
    if isinstance(process, bool):
        return [dict(ANY_PROCESS)] if process else []
    if not isinstance(process, list):
        raise RegistryError("`capabilities.process` must be true, false or a list of rules")
    if not v03:
        raise RegistryError("[[capabilities.process]] rules need plugin API 0.3")
    rules = []
    for rule in process:
        if not isinstance(rule, dict) or set(rule) - {"command", "args"}:
            raise RegistryError(f"invalid process rule {rule!r}")
        command, args = rule.get("command"), rule.get("args", ["**"])
        if not isinstance(command, str) or not command.strip():
            raise RegistryError(f"invalid process rule {rule!r}: `command` is missing")
        if not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
            raise RegistryError(f"invalid process rule {rule!r}: `args` must be strings")
        rules.append({"command": command, "args": list(args)})
    return rules


def _download_rules(download: Any, v03: bool) -> list[dict[str, str]]:
    """`[[capabilities.download]]`: the URLs the host may fetch for the plugin."""
    if not isinstance(download, list):
        raise RegistryError("`capabilities.download` must be a list of rules")
    if download and not v03:
        raise RegistryError("[[capabilities.download]] needs plugin API 0.3")
    rules = []
    for rule in download:
        if not isinstance(rule, dict) or set(rule) - {"host", "path"}:
            raise RegistryError(f"invalid download rule {rule!r}")
        host, path = rule.get("host"), rule.get("path", "/**")
        if not isinstance(host, str) or not HOST_NAME_PATTERN.match(host):
            raise RegistryError(f"invalid download rule {rule!r}: `host` must be a host name")
        if not isinstance(path, str) or not path.startswith("/"):
            raise RegistryError(f"invalid download rule {rule!r}: `path` must start with /")
        rules.append({"host": host, "path": path})
    return rules


def check_manifest(manifest: dict[str, Any], plugin_id: str, version: str) -> dict[str, Any]:
    """Validate a package's `plugin.toml` against its entry and release, and
    return the capabilities it requests.

    `process` stays a boolean for clients from before the rules (API 0.3);
    `process_rules` and `download` carry the rules themselves."""
    if manifest.get("id") != plugin_id:
        raise RegistryError(f"manifest id {manifest.get('id')!r} is not {plugin_id!r}")
    if manifest.get("version") != version:
        raise RegistryError(
            f"manifest version {manifest.get('version')!r} is not the release's {version!r}"
        )
    for key in ("name", "api"):
        if not isinstance(manifest.get(key), str) or not manifest[key]:
            raise RegistryError(f"manifest `{key}` is missing")
    if not api_compatible(manifest["api"]):
        raise RegistryError(f"plugin API {manifest['api']} is not supported by Intelicraft")
    v03 = _api(manifest) >= (0, 3)
    declares = [table for table in DECLARATIVE_TABLES if manifest.get(table)]
    if declares and not v03:
        raise RegistryError(f"`{declares[0]}` in plugin.toml needs plugin API 0.3")
    component = manifest.get("component")
    if component is None:
        # A plugin without code is made of its declarations.
        if not v03:
            raise RegistryError("manifest `component` is missing")
        if not declares:
            raise RegistryError(
                "the plugin has no component and declares no grammars, languages, "
                "themes, color schemes or keymaps"
            )
    elif not isinstance(component, str) or not component:
        raise RegistryError("manifest `component` is missing")
    capabilities = manifest.get("capabilities", {}) or {}
    if capabilities.get("network"):
        raise RegistryError("the `network` capability is not available")
    editor = capabilities.get("editor", "none")
    if editor not in ("none", "read", "write"):
        raise RegistryError(f"unknown editor access {editor!r}")
    fs = []
    for request in capabilities.get("fs", []) or []:
        root, access = request.get("root"), request.get("access", "read")
        valid = (root in ("project", "data") and access in ("read", "read-write")) or (
            root == "plugin" and access == "read"
        )
        if not valid:
            raise RegistryError(f"invalid fs capability {request!r}")
        fs.append({"root": root, "access": access})
    process_rules = _process_rules(capabilities.get("process", False), v03)
    download = _download_rules(capabilities.get("download", []) or [], v03)
    return {
        "editor": editor,
        "process": bool(process_rules),
        "process_rules": process_rules,
        "download": download,
        "fs": fs,
    }


def _package_path(path: Any, what: str) -> str:
    """A manifest path as the archive names it; it must stay in the package."""
    if not isinstance(path, str) or not path:
        raise RegistryError(f"{what}: a path is missing")
    parts = [part for part in path.split("/") if part not in ("", ".")]
    if path.startswith("/") or "\\" in path or ".." in parts or not parts:
        raise RegistryError(f"{what}: {path!r} must be a relative path inside the package")
    return "/".join(parts)


def declared_files(manifest: dict[str, Any]) -> tuple[list[str], list[str]]:
    """The files and the directories a manifest says its package holds:
    the component, one `grammars/<name>.wasm` per grammar, the files of
    themes, color schemes and keymaps, and the query directories of
    languages."""
    files, directories = [], []
    if manifest.get("component"):
        files.append(_package_path(manifest["component"], "component"))
    for name in manifest.get("grammars", {}) or {}:
        if not GRAMMAR_NAME_PATTERN.match(name):
            raise RegistryError(f"invalid grammar name {name!r}")
        files.append(f"grammars/{name}.wasm")
    for table in ("themes", "color-schemes", "keymaps"):
        for item in manifest.get(table, []) or []:
            files.append(_package_path(item.get("path"), table))
    for language in manifest.get("languages", []) or []:
        if "queries" in language:
            directories.append(_package_path(language["queries"], "languages.queries"))
    return files, directories


def read_grammars(manifest: dict[str, Any], archive: zipfile.ZipFile) -> list[dict[str, Any]]:
    """The grammars built into a package: what the manifest declares, with
    the licence the publish action recorded in `grammars/<name>.toml`
    (`None` when the package was packed without it)."""
    names = set(archive.namelist())
    grammars = []
    for name, table in sorted((manifest.get("grammars", {}) or {}).items()):
        repository, rev = table.get("repository"), table.get("rev")
        if not isinstance(repository, str) or not repository.startswith("https://"):
            raise RegistryError(f"grammar {name}: `repository` must be an https:// URL")
        if not isinstance(rev, str) or not REV_PATTERN.match(rev):
            raise RegistryError(f"grammar {name}: `rev` must be a full commit hash")
        licence = None
        if f"grammars/{name}.toml" in names:
            try:
                built = tomllib.loads(archive.read(f"grammars/{name}.toml").decode("utf-8"))
            except (UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
                raise RegistryError(f"grammars/{name}.toml: {error}") from error
            if built.get("repository") != repository or built.get("rev") != rev:
                raise RegistryError(
                    f"grammars/{name}.toml was built from another source than plugin.toml declares"
                )
            if isinstance(built.get("license"), str):
                licence = built["license"]
        grammars.append(
            {
                "name": name,
                "repository": repository,
                "rev": rev.lower(),
                "path": table.get("path"),
                "license": licence,
            }
        )
    return grammars


@dataclasses.dataclass
class Package:
    manifest: dict[str, Any]
    readme: str | None
    icon: str | None
    grammars: list[dict[str, Any]] = dataclasses.field(default_factory=list)


def read_package(data: bytes, plugin_id: str, version: str) -> Package:
    """Open a release asset and validate it."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as error:
        raise RegistryError(f"the asset is not a zip archive: {error}") from error
    names = set(archive.namelist())
    for name in names:
        if name.startswith("/") or ".." in Path(name).parts:
            raise RegistryError(f"unsafe path in the archive: {name}")
    if "plugin.toml" not in names:
        raise RegistryError("the archive has no plugin.toml at its root")
    try:
        manifest = tomllib.loads(archive.read("plugin.toml").decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise RegistryError(f"plugin.toml: {error}") from error
    check_manifest(manifest, plugin_id, version)
    files, directories = declared_files(manifest)
    for file in files:
        if file not in names:
            what = "the component" if file == manifest.get("component") else "the declared file"
            raise RegistryError(f"{what} {file} is not in the archive")
    for directory in directories:
        if not any(name.startswith(f"{directory}/") and not name.endswith("/") for name in names):
            raise RegistryError(f"the declared directory {directory} is not in the archive")
    grammars = read_grammars(manifest, archive)
    readme = None
    if "README.md" in names:
        raw = archive.read("README.md")[:MAX_README_BYTES]
        readme = raw.decode("utf-8", errors="replace")
    icon = None
    if "icon.svg" in names:
        raw = archive.read("icon.svg")
        if len(raw) <= MAX_ICON_BYTES:
            icon = raw.decode("utf-8", errors="replace")
    return Package(manifest, readme, icon, grammars)


class GitHub(Protocol):
    def repo(self, repo: str) -> dict[str, Any]: ...
    def releases(self, repo: str) -> list[dict[str, Any]]: ...
    def download(self, url: str) -> bytes: ...
    def attested(self, repo: str, sha256: str) -> bool: ...


class GitHubApi:
    """The GitHub REST API, authenticated with a token when there is one."""

    def __init__(self, token: str | None) -> None:
        self.token = token

    def _request(self, url: str, accept: str = "application/vnd.github+json") -> bytes:
        request = urllib.request.Request(url, headers={"Accept": accept})
        request.add_header("User-Agent", "intelicraft-plugin-registry")
        if self.token:
            request.add_header("Authorization", f"Bearer {self.token}")
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.read()

    def _json(self, path: str) -> Any:
        return json.loads(self._request(f"https://api.github.com/{path}"))

    def repo(self, repo: str) -> dict[str, Any]:
        return self._json(f"repos/{repo}")

    def releases(self, repo: str) -> list[dict[str, Any]]:
        return self._json(f"repos/{repo}/releases?per_page=100")

    def download(self, url: str) -> bytes:
        return self._request(url, accept="application/octet-stream")

    def attested(self, repo: str, sha256: str) -> bool:
        try:
            result = self._json(f"repos/{repo}/attestations/sha256:{sha256}")
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return False
            raise
        return bool(result.get("attestations"))


def release_version(tag: str) -> str | None:
    """`v1.2.3`, `1.2.3` or `<id>-v1.2.3` tags name version 1.2.3."""
    match = re.search(r"(?:^|[-/])v?(\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)$", tag)
    return match[1] if match else None


def build_entry(
    entry: Entry,
    github: GitHub,
    verified: set[str],
    previous: dict[str, Any] | None,
    log: Callable[[str], None] = print,
) -> dict[str, Any] | None:
    """One plugin's index record, or `None` when it has no usable release.

    Versions already in `previous` (matched by asset id and digest) are reused
    without downloading their asset again.
    """
    repo = github.repo(entry.repo)
    known = {}
    if previous:
        known = {v.get("asset_id"): v for v in previous.get("versions", [])}
    versions: list[dict[str, Any]] = []
    newest: Package | None = None
    downloads = 0
    for release in github.releases(entry.repo):
        if release.get("draft"):
            continue
        version = release_version(release.get("tag_name", ""))
        if not version:
            continue
        name = f"{entry.id}-{version}.zip"
        asset = next((a for a in release.get("assets", []) if a.get("name") == name), None)
        if asset is None:
            continue
        downloads += int(asset.get("download_count", 0))
        cached = known.get(asset["id"])
        # A record from before `grammars` was indexed is read again once.
        if (
            cached
            and cached.get("updated") == asset.get("updated_at")
            and "grammars" in cached
        ):
            versions.append(cached)
            continue
        try:
            data = github.download(asset["browser_download_url"])
            package = read_package(data, entry.id, version)
        except (RegistryError, urllib.error.URLError) as error:
            log(f"{entry.id} {version}: skipped: {error}")
            continue
        sha256 = hashlib.sha256(data).hexdigest()
        if newest is None:
            newest = package
        versions.append(
            {
                "version": version,
                "api": package.manifest["api"],
                "url": asset["browser_download_url"],
                "sha256": sha256,
                "size": len(data),
                "published": release.get("published_at"),
                "prerelease": bool(release.get("prerelease")),
                "capabilities": check_manifest(package.manifest, entry.id, version),
                "grammars": package.grammars,
                "attested": github.attested(entry.repo, sha256),
                "asset_id": asset["id"],
                "updated": asset.get("updated_at"),
                "name": package.manifest["name"],
                "description": package.manifest.get("description", ""),
                "readme": package.readme,
                "icon": package.icon,
            }
        )
    if not versions:
        log(f"{entry.id}: no release has a {entry.id}-<version>.zip asset")
        return None
    versions.sort(key=lambda v: _version_key(v["version"]), reverse=True)
    latest = next((v for v in versions if not v["prerelease"]), versions[0])
    return {
        "id": entry.id,
        "name": latest["name"],
        "description": latest["description"] or repo.get("description") or "",
        "repo": entry.repo,
        "homepage": repo.get("homepage") or repo.get("html_url"),
        "tags": list(entry.tags),
        "verified": entry.owner.lower() in verified,
        "stars": int(repo.get("stargazers_count", 0)),
        "downloads": downloads,
        "updated": latest["published"],
        "readme": latest["readme"],
        "icon": latest["icon"],
        "versions": versions,
    }


def _version_key(version: str) -> tuple:
    core, _, pre = version.partition("-")
    numbers = tuple(int(part) for part in core.split("+")[0].split("."))
    # A release sorts after its pre-releases.
    return numbers + ((1,) if not pre else (0, pre))


def load_entries(directory: Path) -> list[Entry]:
    return [Entry.load(path) for path in sorted(directory.glob("*.toml"))]


def load_verified(path: Path) -> set[str]:
    if not path.exists():
        return set()
    owners = tomllib.loads(path.read_text(encoding="utf-8")).get("owners", [])
    return {owner.lower() for owner in owners}


def build_index(
    entries: list[Entry],
    github: GitHub,
    verified: set[str],
    previous: dict[str, Any] | None = None,
    now: datetime | None = None,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    previous_by_id = {p["id"]: p for p in (previous or {}).get("plugins", [])}
    plugins = []
    for entry in entries:
        try:
            record = build_entry(entry, github, verified, previous_by_id.get(entry.id), log)
        except urllib.error.URLError as error:
            log(f"{entry.id}: GitHub request failed: {error}")
            record = previous_by_id.get(entry.id)
        if record:
            plugins.append(record)
    return {
        "schema": INDEX_SCHEMA,
        "generated": (now or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "plugins": plugins,
    }
