# StarAtlas local MCP (source-only candidate)

Optional host-started stdio integration for agents that can actually launch a local process. It is not a service, listener, model, background worker, or game capture tool. The overlay does not start it. No SDK install, API key, paid LLM API, vendor upload or remote network connection is required by this server. The agent host may itself have separate costs and permissions.

## What is available

- **list_regions**: outdoor region and static public POI category counts.
- **search_points**: exact static IDs and Korean display names, category and map coordinates; region required, bounded category/name/species filter and pagination.
- **list_routes / get_route**: optional user-selected local catalog metadata and existing IDs only. Disabled unless an index.json is explicitly supplied at process startup. No arbitrary path argument or full third-party route bodies.
- **create_route_draft**: exact selected IDs in order, explicit break indices, title; returns a small local draft JSON and proposed straight-line distance. The tool never writes, activates, auto-completes, closes loops or controls the game.

Paste the returned draft_json into the existing **AI 경로 만들기** dialog and choose **MCP 초안 JSON 검증 및 미리보기**. The actual overlay resolves and checks the static ID/geometry again; preview then separately confirm a new local catalog snapshot. Existing catalog, navigation and completion remain unchanged. Source data is a proposed visit sequence, not proof of shortest walkable paths, terrain, obstacles or teleport connectivity.

The static provider parses only fixed bundled public map asset filenames, lazily per outdoor region, without MapDatabase/profiles/Qt/CV/numpy imports or state hydration. Exact IDs/category/raw-name and world/native geometry parity against the prior cleaned static fixture: 12,239 points, zero missing/mismatch, Korean display names zero remaining Hanzi. Local parse of all three maps took about 0.69s once on the dev machine (not an idle resource/FPS benchmark). No new static data bundle is added. The local catalog rejects symlink/reparse paths, validates exact route payload hashes and has no arbitrary file read tool. No /api/live or workshop endpoint access, current position, account identity, profile, completion, clipboard read, input, shell, upload, or HTTP proxy.

## Launch and client configuration (illustrative, not installed)

Use your existing Python interpreter and absolute path to this source checkout. Configure only in a trusted local host. Keep catalog access off unless the selected catalog is appropriate for your agent to read. A cloud agent or client may transmit tool result information externally according to its own configuration; do not expose private catalog data unnecessarily.

Basic command:
```text
python -B -X utf8 <installation>/staratlas_mcp.py
```
Optional argument: --catalog-index <user-selected-local-index.json>. Supply it as two separate argv strings. No other broad permissions.

VS Code mcp.json:
```json
{"servers":{"staratlas":{"type":"stdio","command":"<python-executable>","args":["-B","-X","utf8","<installation>/staratlas_mcp.py"]}}}
```
Codex config.toml (local CLI/IDE/Desktop Codex host):
```toml
[mcp_servers.staratlas]
command = "<python-executable>"
args = ["-B", "-X", "utf8", "<installation>/staratlas_mcp.py"]
```
Replace placeholders locally. Do not copy these into arbitrary remote/hosted chat configuration. Actual host attachment has not been tested. The manual compact prompt remains the no-MCP fallback for free web models.

## Protocol and compatibility limits

Limited legacy MCP 2024-11-05 and 2025-11-25: initialize, notifications/initialized, ping, tools/list, tools/call. Strict newline UTF-8 JSON-RPC, duplicate keys/nonfinite rejected; 256 KiB request, 512 KiB response limits, stdout protocol only, EOF ends the process. Legacy 2024 uses text content containing JSON; 2025 adds structuredContent and tool annotations. Modern 2026 discovery returns method-not-found explicitly so clients with legacy fallback can negotiate. No claim of complete MCP implementation (modern metadata, batch, subscriptions, sampling, resources, prompts, HTTP/SSE are not implemented). Unknown tools/protocol methods fail closed. The server itself performs no operations on game/live account data.

NVIDIA G-Assist is a separate host/wrapper protocol, not this raw MCP binary. The official SDK child speaks legacy 2024-11-05 MCP; a potential future wrapper uses NVIDIA's official MCPPlugin and StdioTransport with fixed argv, limited allowlisted tools, poll_interval=0 and auto_refresh_session=False. No wrapper installed/launched, no host compatibility claim. G-Assist's GPU-memory requirement beyond gameplay exceeds the practical headroom reported on an RTX 3070 during this game; keep it separate and test only when game is closed.

References:
- [Legacy 2024 lifecycle](https://modelcontextprotocol.io/specification/2024-11-05/basic/lifecycle), [2025 lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle), [modern discovery](https://modelcontextprotocol.io/specification/2026-07-28/server/discover)
- [VS Code MCP config](https://code.visualstudio.com/docs/agents/reference/mcp-configuration), [OpenAI Codex MCP configuration](https://developers.openai.com/codex/mcp)
- [NVIDIA official MCP SDK](https://github.com/NVIDIA/G-Assist/blob/main/plugins/sdk/python/gassist_sdk/mcp.py), [NVIDIA stdio plugin example](https://github.com/NVIDIA/G-Assist/tree/main/plugins/examples/mcp-stdio-example), [G-Assist hardware](https://www.nvidia.com/en-us/software/nvidia-app/g-assist/)

## Regression checks

```text
python -B -m unittest discover -s tests -p test_mcp_stdio.py
python -B -m unittest discover -s tests -p test_ai_route_prompt.py
```
Synthetic protocol/lifecycle, malformed JSON/UTF8/oversize recovery, argument bounds, unknown IDs/path, draft geometry, exact local artifact reuse, selected catalog immutability, and no runtime module imports. Windows symlink creation test skips when privilege unavailable. GUI smoke and real MCP host handshake/idle measurements deferred while game active. No NVIDIA model, external API, real host, overlay launch, deployment or push performed.
