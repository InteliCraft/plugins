# `index.json`

The marketplace server at https://plugins.intelicraft.dev serves the index
Intelicraft reads, `GET /v1/index.json` (schema 2), with a detached Ed25519
signature at `/v1/index.json.sig`. This repository's GitHub Pages site
mirrors both after every change, at
`https://intelicraft.github.io/plugins/index.json`.

The format, the signature and the rest of the API are documented in
[`docs/marketplace-api.md`](https://github.com/InteliCraft/marketplace/blob/main/docs/marketplace-api.md)
in the marketplace repository. Clients must ignore fields they don't know
about; a client that sees a `schema` newer than its own should tell the
user to update.

`scripts/registry.py` still reads entries and checks packages for the
Validate workflow; schema 1, which it can also build, is no longer
published.
