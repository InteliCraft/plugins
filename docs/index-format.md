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
          "api": "0.1",
          "url": "https://github.com/jane/hello/releases/download/v1.1.0/hello-1.1.0.zip",
          "sha256": "…",
          "size": 48213,
          "published": "2026-12-02T00:00:00Z",
          "prerelease": false,
          "capabilities": {
            "editor": "read",
            "process": true,
            "fs": [{ "root": "project", "access": "read" }]
          },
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
| `capabilities` | What the plugin asks for, so a client can show it before installing. |
| `attested` | Whether GitHub has a build provenance attestation for the asset's digest. |
| `prerelease` | From the GitHub release. Clients offer pre-releases only on request. |
| `asset_id`, `updated` | Used by the index builder to skip assets it has already checked. |
