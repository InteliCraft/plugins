# Intelicraft plugin registry

The list of plugins that Intelicraft's marketplace offers (Settings › Plugins ›
Marketplace, and [intelicraft.dev/plugins](https://intelicraft.dev/plugins)):

- **Each plugin is its own GitHub repository.** Its issues are where users
  report problems.
- **Each version is a GitHub release** of that repository, with a
  `<id>-<version>.zip` asset, listed by its CI the moment it is released.
- **This repository says which plugins exist**, one file each in `plugins/`.
  The marketplace server at [plugins.intelicraft.dev](https://plugins.intelicraft.dev)
  re-reads it on every push (a webhook) and serves the signed
  [`index.json`](https://plugins.intelicraft.dev/v1/index.json) Intelicraft
  reads, with users' star ratings and install counts.

## Publishing a plugin

1. **Write the plugin.** See
   [docs/plugins.md](https://github.com/InteliCraft/editor/blob/main/docs/plugins.md)
   in the Intelicraft repository. It's a `plugin.toml` manifest and, for a
   plugin with code, a Cargo package built for `wasm32-wasip2`. A plugin
   without code (languages on tree-sitter grammars, themes, color schemes,
   keymaps) is the manifest and its files.

2. **Release it with the publish action.** Add this to your plugin's
   repository as `.github/workflows/release.yml`:

   ```yaml
   name: Release
   on:
     release:
       types: [published]
   jobs:
     publish:
       runs-on: ubuntu-latest
       permissions:
         contents: write
         id-token: write
         attestations: write
       steps:
         - uses: actions/checkout@v5
         - uses: InteliCraft/actions/publish@v1
           with:
             package: my-plugin          # the Cargo package; leave out for a plugin without code
             plugin-dir: .               # where plugin.toml, README.md and icon.svg are
             include: data               # optional: more files or folders to pack
   ```

   Then publish a GitHub release whose tag names the manifest's version, such
   as `v1.0.0`. [`InteliCraft/actions/publish`](https://github.com/InteliCraft/actions)
   builds the plugin and the tree-sitter grammars its manifest declares
   (`[grammars.<name>]`, by repository and commit), and packs
   `<id>-<version>.zip`. It attests the zip's build provenance, attaches it
   to the release, and hands the release to the marketplace with the job's
   OIDC token; the marketplace lists only attested builds.

3. **Add your plugin to the registry.** Open a pull request that adds
   `plugins/<id>.toml`:

   ```toml
   id = "my-plugin"              # the id in plugin.toml
   repo = "you/my-plugin"        # the GitHub repository with the releases
   tags = ["language", "rust"]   # optional, at most 8
   ```

   The Validate check downloads your newest release and checks the package,
   the same way Intelicraft does. A maintainer merges the pull request; you
   must own the repository. Then re-run the release job of your newest
   release to list it. Later releases are listed by their own release job
   within seconds, with no pull request needed.

### The package

`<id>-<version>.zip` holds, at its root:

| File | |
| --- | --- |
| `plugin.toml` | The manifest. Its `id` and `version` must match the entry and the release. |
| the component | The file `component` names, usually `plugin.wasm`. A plugin without code (API 0.3) has none, and must declare something instead. |
| declared files | Every file the manifest names must be there: `path` of `[[themes]]`, `[[color-schemes]]` and `[[keymaps]]`, and the `queries` directory of `[[languages]]`. The publish action packs them. |
| `grammars/<name>.wasm` | One per `[grammars.<name>]`, built by the publish action from the grammar's repository at its commit, with `grammars/<name>.toml` (repository, rev, licence) and `grammars/<name>.LICENSE` next to it. The action only builds grammars under MIT, Apache-2.0, BSD-2-Clause, BSD-3-Clause, ISC, Zlib or the Unlicense. The marketplace shows each grammar's repository, commit and licence. |
| `README.md` | Optional. Shown on the plugin's page in the marketplace. |
| `icon.svg` | Optional, at most 64 KiB. The plugin's icon in the list. |
| anything else | Files and folders the plugin reads from `root = "plugin"`; list them in the workflow's `include`. |

A plugin's API version (`api` in `plugin.toml`) must be one that Intelicraft
supports, currently `0.1` to `0.3`. A plugin can't ask for the `network`
capability. The processes it may run (`[[capabilities.process]]`) and the
URLs the host may download for it (`[[capabilities.download]]`) are listed
in the index, and Intelicraft shows them before installing.

## Verified publishers

`owners.toml` lists the publishers whose plugins get the verified badge.
Maintainers add owners after checking who they are.

## The index format

See [docs/index-format.md](docs/index-format.md).

## Licence

The scripts and workflows are licensed under MIT OR Apache-2.0. Each plugin
has its own licence.
