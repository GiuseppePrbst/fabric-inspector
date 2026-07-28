# Codex MCP setup

Codex Desktop launches the command in its own host environment. A VS Code
window connected to WSL does not prove Codex is also running in WSL.

## Windows

Confirm this works in PowerShell:

```powershell
uv --version
uv --directory C:/Users/giuseppe.proboste/fabric-inspector run python -m fabric_inspector
```

Then add:

```toml
[mcp_servers.fabric_inspector]
command = "uv"
args = [
  "--directory",
  "C:/Users/giuseppe.proboste/fabric-inspector",
  "run",
  "python",
  "-m",
  "fabric_inspector"
]
```

Forward slashes avoid TOML escaping problems on Windows.

## WSL

WSL is not installed on the machine used for the initial validation. After WSL,
Python, and `uv` are installed inside the chosen distribution, verify:

```bash
uv --version
test -d "/mnt/c/Users/giuseppe.proboste/fabric-inspector"
uv --directory "/mnt/c/Users/giuseppe.proboste/fabric-inspector" run python -m fabric_inspector
```

Configuration:

```toml
[mcp_servers.fabric_inspector]
command = "uv"
args = [
  "--directory",
  "/mnt/c/Users/giuseppe.proboste/fabric-inspector",
  "run",
  "python",
  "-m",
  "fabric_inspector"
]
```

This variant only works when Codex can execute Linux commands in that WSL
distribution. If Codex runs on Windows, use the Windows command even when VS
Code uses WSL.

## Verify

Reload MCP servers in Codex and invoke `system_health`. Expected state:

- MCP and configuration: available.
- Local OneLake: available when its path exists and is readable.
- Fabric SQL: available when server and database are configured. Live
  authentication is checked only by a manual SQL tool and can open Microsoft
  Entra in the browser.
- Parquet/Delta and graph: available locally after `uv sync`; placeholders
  remain unavailable until downloaded by the user outside fabric-inspector.
- Fabric REST: available when an exact workspace allowlist is configured.

If `uv` is not found, use its absolute executable path or adjust the
environment used by Codex. Endpoint identifiers may use the per-user TOML;
never place passwords, client secrets, connection strings, or tokens there.
