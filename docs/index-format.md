# `index.json`, schema 1

Published at `https://intelicraft.github.io/plugins/index.json`. Clients
must ignore fields they don't know about. A client that sees a `schema`
newer than its own should tell the user to update.

```json
{
  "schema": 1,
  "generated": "2026-12-18T12:17:00Z",
  "plugins": [
    {
      "id": "hello",
      "name": "Hello",
      "description": "Says hello.",
      "repo": "jane/hello",
      "homepage": "https://github.com/jane/hello",
      "tags": ["demo"],
      "verified": false,
      "stars": 7,
      "downloads": 12,
      "updated": "2026-12-02T00:00:00Z",
      "readme": "# Hello\n…",
      "icon": "<svg …>",
      "versions": [
        {
          "version": "1.1.0",
          "api": "0.3",
          "url": "https://github.com/jane/hello/releases/download/v1.1.0/hello-1.1.0.zip",
          "sha256": "…",
          "size": 48213,
          "published": "2026-12-02T00:00:00Z",
          "prerelease": false,
          "capabilities": {
            "editor": "read",
            "process": true,
            "process_rules": [{ "command": "rust-analyzer", "args": ["**"] }],
            "download": [{ "host": "github.com", "path": "/rust-lang/rust-analyzer/releases/**" }],
            "fs": [{ "root": "project", "access": "read" }]
          },
          "grammars": [
            {
              "name": "xml",
              "repository": "https://github.com/tree-sitter-grammars/tree-sitter-xml",
              "rev": "4b64dd3a03ec002258d6268d712fd93716d6ab57",
              "path": "xml",
              "license": "MIT"
            }
          ],
          "attested": true,
          "name": "Hello",
          "description": "Says hello.",
          "readme": "# Hello\n…",
          "icon": null,
          "asset_id": 123,
          "updated": "2026-12-02T00:00:00Z"
        }
      ]
    }
  ]
}
```

## Plugin fields

| Field | |
| --- | --- |
| `id` | The plugin id, as in `plugin.toml`. |
| `name`, `description`, `readme`, `icon` | From the newest stable version. `readme` is Markdown and `icon` is SVG text; either may be `null`. |
| `repo` | The GitHub repository, `owner/name`. |
| `homepage` | The repository's homepage, or else its GitHub page. |
| `tags` | From the registry entry. |
| `verified` | Whether the owner is in `owners.toml`. |
| `stars` | The repository's stars, used as the plugin's rating. |
| `downloads` | The download counts of every version's asset, added up. |
| `updated` | When the newest stable version was published. |
| `versions` | Newest first. Pre-releases sort before their release. |

## Version fields

| Field | |
| --- | --- |
| `url` | The release asset. Clients download only from `github.com` and `objects.githubusercontent.com`. |
| `sha256`, `size` | Of the asset. Clients must reject a download that doesn't match. |
| `api` | The plugin API version from the manifest. |
| `capabilities` | What the plugin asks for, so a client can show it before installing. See below. |
| `grammars` | The tree-sitter grammars built into the package: `name`, `repository`, `rev` (the commit), `path` (or `null`) and `license`, the SPDX expression the publish action found in the grammar's source (`null` for a package packed without it). Absent in records from before grammars were indexed. |
| `attested` | Whether GitHub has a build provenance attestation for the asset's digest. |
| `prerelease` | From the GitHub release. Clients offer pre-releases only on request. |
| `asset_id`, `updated` | Used by the index builder to skip assets it has already checked. |

## Capabilities

| Field | |
| --- | --- |
| `editor` | `"none"`, `"read"` or `"write"`. |
| `fs` | The directory roots asked for: `root` (`project`, `data` or `plugin`) and `access` (`read` or `read-write`). |
| `process` | Whether the plugin asks to run any process at all. Kept for clients from before the rules. |
| `process_rules` | The processes it asks to run (plugin API 0.3): `command` (a name, an absolute path, `*`, or `$data/<glob>`) and `args` (one glob per argument; a final `**` matches the rest). A manifest's `process = true` is the one rule `{"command": "*", "args": ["**"]}`. Absent in older records: then `process: true` means any process. |
| `download` | The URLs it asks the host to download for it (plugin API 0.3): `host` and a `path` glob. A plugin has no other network access. |

`process_rules`, `download` and `grammars` were added without a new
`schema`: old clients ignore them and keep reading `process`.
