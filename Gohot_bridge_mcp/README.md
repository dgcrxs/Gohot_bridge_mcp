# godot-bridge-mcp (Python server)

[![Protocol](https://img.shields.io/badge/protocol-2.0-blue)]() [![Version](https://img.shields.io/badge/version-2.1.0-green)]() [![Godot](https://img.shields.io/badge/Godot-4.3%E2%80%934.8-478cbf)]() [![Blender](https://img.shields.io/badge/Blender-3.x%20%7C%204.x%20%7C%205.x-orange)]() [![MCP SDK](https://img.shields.io/badge/MCP%20SDK-1.x%20%7C%202.x-green)]() [![License](https://img.shields.io/badge/license-MIT-lightgrey)]()

Python side of **Godot Bridge MCP** — a stdio MCP server that drives a live Godot 4
editor over a local WebSocket, and (opt-in) a Blender addon + cross-app asset pipeline.
Product version **2.1.0**, wire protocol stays **2.0** (decoupled; old clients keep working).

```bash
pip install -e .
godot-bridge-mcp --version        # godot-bridge-mcp 2.1.0 (protocol 2.0, ...)
godot-bridge-mcp --schema         # typed JSON schemas (one JSON line)
```

Configure your MCP client with `command = "godot-bridge-mcp"`. The Godot addon
must be enabled in the project; the Blender addon is optional and off by default.

- Protocol contract: [PROTOCOL.md](PROTOCOL.md) (2.0 body + 2.1.0 appendices)
- Client setup: [docs/clients.md](docs/clients.md)
- Tool reference: [docs/tools.md](docs/tools.md)
- Architecture / connectors / recipes: [docs/architecture.md](docs/architecture.md) ·
  [docs/connectors.md](docs/connectors.md) · [docs/recipes.md](docs/recipes.md)
- Full documentation: [../README.md](../README.md)

## Requirements

| Component | Version | Notes |
|---|---|---|
| Godot | **4.3 – 4.8** | Full dock capability on **4.8** (`EditorDock`, 4.6+); 4.3–4.5 fall back to bottom panel. No `EditorDock.DOCK_SLOT_*` / `add_control_to_dock`. |
| Blender | 3.x / 4.x / 5.x | Optional; 2.79 unsupported. Addon + socket bridge. |
| Python | 3.10+ | `mcp>=1.30`, `websockets>=12`, `pydantic>=2.0,<3` (graceful fallback if absent). |
| MCP SDK | 1.x or 2.x | `FastMCP` (1.x) / `MCPServer` (2.x) both supported. |

Godot 4.8 delivers the complete capability set (EditorDock with configurable
title/icon/slot/layouts). Older 4.3–4.5 builds keep all tools but use the legacy
bottom-panel UI; runtime and protocol features are unchanged.

## 从旧版迁移 / Migrating from 2.0.x

- No protocol change: handshake stays `2.0`, all 74 `godot_*` tool names and the
  17 error codes are identical. Just upgrade both the Python package and the
  Godot addon to 2.1.0.
- Responses now additionally carry `data` and `error.category`; **all original
  top-level fields are preserved**, so existing clients reading e.g. `payload["path"]`
  are unaffected. Failures set `data=null`.
- The dock moved to `EditorDock` on Godot 4.6+; on 4.8 you may see a real dock
  instead of the bottom panel. Configure it via `mcp_bridge/dock_*` project
  settings. No action needed on 4.3–4.5 (automatic fallback).
- New optional capabilities are **off by default** (blender toolset, run_python),
  so a plain upgrade cannot introduce new writes or unexpected behavior.
- `--http` still works but is deprecated; prefer `--transport http [host:port]`.

## 工具组与门控 / Toolsets & gating

Four groups: `core` (read), `edit` (write), `runtime` (write), `blender` (write,
**off**). Godot's three groups default on for backward compatibility.

```bash
godot-bridge-mcp --toolset core,edit          # runtime + blender hidden
godot-bridge-mcp --toolset none               # no tools registered
```

Precedence: CLI `--toolset` > `GODOT_MCP_TOOLSETS` > mcp.json `toolsets` >
manifest default. `blender_run_python` needs a **double opt-in**: the `blender`
group plus `GODOT_MCP_BLENDER_PYTHON=1` (and the addon preference). A disabled
tool is never registered or callable.

## 安全模型 / Security model

- Both bridges bind **only `127.0.0.1`**; first-frame token auth, wrong token closes
  the socket. Diagnostics/audits go to stderr; stdout carries only single-line JSON.
- Godot file paths are restricted to `res://` / `user://` and must stay inside the
  project (`1005` otherwise); GDScript execution runs in an isolated temp node.
- Blender read ops never push undo; writes push exactly one undo step. The socket
  thread never touches `bpy`. `blender_run_python` is **dangerous**, default-off,
  double opt-in, stderr-audited and output-truncated.
- Cross-app rollback is **not** atomic: `pipeline_import_asset` returns per-stage
  status and `failed_stage`; the P1 compensation hook is an interface slot only.

## 参考实现 / Reference implementation

A minimal connector is a JSON manifest + an adapter class; adding one never
touches server registration code. See [docs/connectors.md](docs/connectors.md)
and `server/connectors/manifests/git-lfs.template.json` (documentation template,
no write implementation). Godot ops live in `addons/godot_mcp/core/*.gd`; Blender
ops in `addons/blender_mcp/ops_*.py`.

## Environment variables

| Variable | Purpose |
|---|---|
| `GODOT_MCP_PROJECT` | Godot project root (find `.godot/mcp_bridge.json`) |
| `GODOT_MCP_PORT` / `GODOT_MCP_TOKEN` / `GODOT_MCP_HANDSHAKE` | bridge discovery overrides |
| `GODOT_MCP_RUNTIME=1` | allow the autoload bridge in an **exported** Godot build (default deny) |
| `GODOT_MCP_TOOLSETS` | comma-separated toolset selection |
| `GODOT_MCP_TRANSPORT` / `GODOT_MCP_HTTP_HOST` / `GODOT_MCP_HTTP_PORT` | transport ABI |
| `GODOT_MCP_BLENDER_HOST` / `_PORT` / `_TOKEN` | Blender addon connection |
| `GODOT_MCP_BLENDER_PYTHON=1` | second opt-in for `blender_run_python` |

## CLI & exit codes

`--transport {stdio,http,sse}` (default `stdio`), `--http [host:port]` (deprecated
alias), `--toolset GROUPS`, `--schema`, `--version`. Stable exit codes:
`127` environment, `124` timeout(environment), `3` version, `4` operation,
`5` parse. stdout = single JSON line; stderr = diagnostics.

## Blender bridge (optional)

1. Copy `addons/blender_mcp/` into Blender's scripts/addons folder and enable the
   **Blender MCP Bridge** addon — the TCP listener starts **only while enabled**.
2. Set the addon token (preferences) and, if needed, `GODOT_MCP_BLENDER_TOKEN`.
3. Enable the toolset: `godot-bridge-mcp --toolset core,edit,runtime,blender`.
4. `pipeline_import_asset(target_path, preset="glb")` exports from Blender and
   refreshes/imports into Godot in three reported stages.

See [addons/blender_mcp/README.md](addons/blender_mcp/README.md) for install,
token and headless usage.

## Testing

```bash
pip install -e ".[dev]"
pytest -q                     # unit + contract tests (Godot/Blender integration skipped)
pytest -q -m port_conflict    # port-conflict scenarios (run alone)
```

Godot/Blender binary tests require a real editor/addon and are skipped in a
sandbox without them.
