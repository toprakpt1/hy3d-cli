# hy3d-cli

[**English**](README.md) | [Türkçe](README.tr.md)

[![CI](https://github.com/toprakpt1/hy3d-cli/actions/workflows/ci.yml/badge.svg)](https://github.com/toprakpt1/hy3d-cli/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)
[![Version](https://img.shields.io/github/v/tag/toprakpt1/hy3d-cli?label=version)](https://github.com/toprakpt1/hy3d-cli/tags)
[![MCP](https://img.shields.io/badge/MCP-stdio-purple.svg)](https://modelcontextprotocol.io/)

Command-line (and MCP) client for [Tencent HY 3D Studio](https://hy3d.tencent.ai).
It does not click through the website: it drives **your own logged-in session**
inside a real Chromium (via Playwright) and talks to the same JSON endpoints
the page itself uses. The session lives in a dedicated browser profile owned
by the CLI — nothing is copied out of your main browser profile except, if you
ask it to, the login cookies for an `import` (see below).

> Unofficial community tool — not affiliated with Tencent. Use it with your own
> account and your own quota; if the site restricts automated access, that risk
> is yours.
>
> The site's WAF rejects requests whose User-Agent contains `HeadlessChrome`
> (HTTP 567 "Access Restricted"), so the CLI sends a normal Chrome UA even when
> headless. Use `--headed` to watch a real window work.

**Pipeline covered:** geometry (text/image → 3D) → texture painting → rigging
(bone binding + skinning) → animation templates, plus status tracking,
downloads, and batch runs. The same pipeline is also exposed as an
[MCP](https://modelcontextprotocol.io/) server (`hy3d-mcp`) for MCP clients
such as Claude Code, Cursor, or any stdio MCP host.

## Features

| Area | Commands |
|---|---|
| Auth | `hy3d auth login` · `auth import` · `auth status` |
| Geometry | `hy3d geo` — text→geometry, image→geometry (50k–1.5M faces, optional A-pose) |
| Texture | `hy3d tex` — texture-paint an existing geometry work |
| Rigging | `hy3d rig` — bind bones + skin a finished character |
| Animation | `hy3d anim` + `hy3d motions` — apply one of the site's motion templates to a rigged character |
| Tracking | `hy3d jobs` · `hy3d show` · `hy3d wait` · `hy3d download` |
| Batch | `hy3d batch props.json` — run a whole JSON list, resumable via the job ledger |
| Parallel runner | `scripts/run_props.py` — keeps several jobs in flight, 429 backoff, resumable state |
| MCP server | `hy3d-mcp` — 10 tools over stdio (see [MCP](#mcp-model-context-protocol)) |
| Diagnostics | `hy3d doctor` — environment + session check |

Everything is **dry-run by default**: the payload is written and printed, but
nothing is submitted to the site. Add `--submit` to actually spend quota.

## Requirements

- Python **3.11+**
- Chromium or Chrome installed on the machine (a Playwright-bundled Chromium
  also works — see step 3 below)
- A Tencent HY 3D Studio account (login is done interactively by you)

## Installation

```bash
git clone https://github.com/toprakpt1/hy3d-cli.git
cd hy3d-cli

python3 -m venv .venv
.venv/bin/pip install -e .
```

Then make sure a browser is available. If Chromium/Chrome is installed
(`chromium`, `chromium-browser`, `google-chrome` on your `PATH`), the CLI
uses it directly. Otherwise install Playwright's bundled Chromium:

```bash
.venv/bin/playwright install chromium
```

Point the CLI at a specific browser binary at any time with
`HY3D_CHROMIUM=/path/to/chrome`.

Verify the setup:

```bash
.venv/bin/hy3d doctor
```

For development (tests + linter):

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest -q
.venv/bin/ruff check .
```

## Authentication (once)

```bash
hy3d auth login            # opens the CLI's own profile; log in with an e-mail code
hy3d auth status           # userId + remaining quota
```

Alternative: import the session from your existing Chromium profile. The
browser may stay open — the CLI only reads a consistent snapshot of the cookie
database and never writes to your profile:

```bash
hy3d auth import --source ~/.config/chromium
```

Locations (override with the env vars in [Configuration](#configuration)):

- Browser profile: `~/.local/share/hy3d-cli/profile`
- Job ledger: `~/.config/hy3d-cli/jobs.json`

## Usage

### The full pipeline

```bash
# 1. text -> geometry (50k faces, standardized A-pose), then wait + download
hy3d geo --prompt "a rusty metal bucket, single object, plain background" \
  --face-count 50k --apose --submit --wait --out raw/

# 2. image -> geometry (the image must already be hosted; upload it on the site first)
hy3d geo --image "https://.../ref.png" --submit --out raw/

# 3. texture-paint the finished geometry
hy3d tex --from rusty_bucket --prompt "rusted galvanized steel, chipped paint" \
  --submit --wait --out raw/

# 4. rig a character (bone binding + skinning); standard A/T-pose humanoids
hy3d rig --from hero --submit --wait --out raw/

# 5. apply an animation template (requires step 4)
hy3d motions                                   # list templates: uid + name
hy3d anim --from hero --motion "Roundhouse Kick" --submit --wait --out raw/
hy3d anim --from hero --motion 0a5a02efef6578e2115c3bc2592ec57e --submit
```

`<worksId>` arguments accept either the site's work id or the ledger `--name`
you gave the job.

### Tracking and downloading

```bash
hy3d jobs                  # recent works
hy3d jobs bucket           # filter by name/id substring
hy3d show <worksId>        # raw JSON of a work
hy3d wait <worksId> --out raw/
hy3d download <worksId> --out raw/ --format fbx   # fbx, glb — whatever the server produced
```

Success is always verified against the site's `get_works_list` response
(`status=2` **and** a file URL) — "the request was sent" never counts as done.

### Batch runs

```bash
hy3d batch props.json              # dry-run: prints what would be submitted
hy3d batch props.json --submit --keep-going --out raw/
```

```json
{
  "items": [
    {
      "name": "rusty_bucket",
      "prompt": "a rusty metal bucket, single object, centered",
      "face_count": 50000,
      "texture_prompt": "rusted galvanized steel, chipped paint"
    },
    {
      "name": "old_radio",
      "prompt": "a broken 1970s radio, single object",
      "face_count": 50000
    }
  ]
}
```

- `--keep-going`: a failed item does not stop the rest of the batch.
- `--limit N`: only the first N items.
- The job ledger prevents double submission: the same `--name` is never sent
  twice, and an interrupted job can be resumed with `hy3d wait <name>`.
- If an item has an `image` field, it goes to the image→geometry endpoint
  instead of text→geometry.

For large prop lists, `scripts/run_props.py` goes further: it keeps a small
pool of generations in flight (the site answers HTTP 429 when too many are
running), polls them with single requests, starts the texture pass as soon as
a geometry is ready, and resumes from a state file next to the manifest:

```bash
python3 scripts/run_props.py --manifest props.json            # plan only
python3 scripts/run_props.py --manifest props.json --submit --out raw/
```

### Post-download conversion hook

Any command that downloads (`geo`, `tex`, `rig`, `anim`, `wait`, `download`,
`batch`) accepts `--post-convert "<command>"`, run on each downloaded file.
`{name}`, `{file}` and `{dir}` are substituted in the command and also
exported as `HY3D_NAME`, `HY3D_FILE`, `HY3D_DIR`:

```bash
hy3d download smoke_crate --out raw/ \
  --post-convert "python3 /path/to/your/convert.py --name {name} --file {file}"
```

### Command reference

Run `hy3d <command> --help` for the full flag list. The most useful flags,
shared by the generation commands: `--submit` (actually send; default is a
dry-run), `--wait` / `--no-wait`, `--timeout`, `--out DIR`, `--format`,
`--name`, `--headed`, `--profile`.

## MCP (Model Context Protocol)

`hy3d-mcp` serves the same session and pipeline as MCP tools over stdio:
`hy3d_status`, `hy3d_list_works`, `hy3d_get_work`, `hy3d_motions`,
`hy3d_generate_geometry`, `hy3d_texture`, `hy3d_rig`, `hy3d_animate`,
`hy3d_wait`, `hy3d_download`.

Add it to an MCP client (paths must be absolute in most clients):

```json
{
  "mcpServers": {
    "hy3d": {
      "command": "/path/to/hy3d-cli/.venv/bin/hy3d-mcp"
    }
  }
}
```

You can also smoke-test it directly: running `hy3d-mcp` by hand expects
JSON-RPC on stdin.

## Configuration

| Environment variable | Default | Purpose |
|---|---|---|
| `HY3D_PROFILE_DIR` | `~/.local/share/hy3d-cli/profile` | Chromium profile (session) directory |
| `HY3D_CONFIG_DIR` | `~/.config/hy3d-cli` | Job ledger (`jobs.json`) directory |
| `HY3D_CHROMIUM` | auto-detected | Explicit path to a Chromium/Chrome binary |

Per-invocation override: `--profile PATH` on any command.

## Limitations / notes

- **Quota:** the site allows roughly "100 times/day" per account; `hy3d auth
  status` shows what remains. Dry-run (default) costs nothing.
- **Rigging** only works on standard A/T-pose humanoid characters, the model
  must be ≤ 500k faces, and a skeleton cannot be taken from a work that came
  from a later pipeline step (e.g. an already-textured work).
- **Animation** requires a rigged work (pipeline stage 7), each template can
  be applied only once per character, and output lands under
  `motionRetargetRsp.historyFbxUrl[motionType]`.
- `--format` can only pick among files the server already produced (`fbx`,
  `glb`). Other formats (obj, usdz) would need the site's `resource/download`
  converter, which is not wired up.
- The tool speaks to the site's private, undocumented JSON endpoints — if the
  site changes its UI/API, parts of this may break. Start with `hy3d doctor`
  when something fails.
- Account risk is yours: if the site restricts automated access, the account
  you logged in with carries the consequences.

## Development

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest -q     # unit tests (no browser, no network)
.venv/bin/ruff check .
```

CI runs the same test + lint pass on every push and pull request.

## License

[MIT](LICENSE) — see the `LICENSE` file.
