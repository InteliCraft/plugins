# Intelicraft plugin registry

The list of plugins that Intelicraft's marketplace offers (Settings › Plugins ›
Marketplace). GitHub does all the hosting:

- **Each plugin is its own GitHub repository.** Its star count is the plugin's
  rating, and its issues are where users report problems.
- **Each version is a GitHub release** of that repository, with a
  `<id>-<version>.zip` asset.
- **This repository lists the plugins**, one file each in `plugins/`. A
  workflow builds [`index.json`](https://intelicraft.github.io/plugins/index.json)
  from them every hour and publishes it on GitHub Pages. Intelicraft reads
  that file.

## Publishing a plugin

1. **Write the plugin.** See
   [docs/plugins.md](https://github.com/InteliCraft/editor/blob/main/docs/plugins.md)
   in the Intelicraft repository. It's a Cargo package built for
   `wasm32-wasip2`, with a `plugin.toml` manifest.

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
             package: my-plugin          # the Cargo package
             plugin-dir: .               # where plugin.toml, README.md and icon.svg are
             include: grammar            # optional: more files or folders to pack
   ```

   Then publish a GitHub release whose tag names the manifest's version, such
   as `v1.0.0`. [`InteliCraft/actions/publish`](https://github.com/InteliCraft/actions)
   builds the plugin and packs `<id>-<version>.zip`. It attests the zip's
   build provenance and attaches it to the release. Intelicraft shows
   attested builds as verified builds.

3. **Add your plugin to the registry.** Open a pull request that adds
   `plugins/<id>.toml`:

   ```toml
   id = "my-plugin"              # the id in plugin.toml
   repo = "you/my-plugin"        # the GitHub repository with the releases
   tags = ["language", "rust"]   # optional, at most 8
   ```

   The Validate check downloads your newest release and checks the package,
   the same way Intelicraft does. A maintainer merges the pull request; you
   must own the repository. Later releases show up within the hour, with no
   pull request needed.

### The package

`<id>-<version>.zip` holds, at its root:

| File | |
| --- | --- |
| `plugin.toml` | The manifest. Its `id` and `version` must match the entry and the release. |
| the component | The file `component` names, usually `plugin.wasm`. |
| `README.md` | Optional. Shown on the plugin's page in the marketplace. |
| `icon.svg` | Optional, at most 64 KiB. The plugin's icon in the list. |
| anything else | Files and folders the plugin reads from `root = "plugin"`, such as a `grammar/` folder; list them in the workflow's `include`. |

A plugin's API version (`api` in `plugin.toml`) must be one that Intelicraft
supports, currently `0.1` and `0.2`. A plugin can't ask for the `network` capability.

## Verified publishers

`owners.toml` lists the publishers whose plugins get the verified badge.
Maintainers add owners after checking who they are.

## The index format

See [docs/index-format.md](docs/index-format.md).

## Licence

The scripts and workflows are licensed under MIT OR Apache-2.0. Each plugin
has its own licence.
