# 客户端配置 / Client Setup

服务端是一个标准 **stdio MCP server**，所以任何支持本地 stdio 的客户端都能接入。
把下面的 `<REPO>` 换成仓库的绝对路径；Windows 示例：`E:/tools/Gohot_bridge_mcp`。

> 推荐做法：先 `pip install -e <REPO>`，然后所有客户端统一用命令 `godot-bridge-mcp`，
> 这样不依赖仓库路径，也不会受 Python 启动目录影响。
> 不安装也可以，直接用 `python <REPO>/Gohot_bridge_mcp/addons/godot_mcp/server.py`。

---

## Claude Code

```bash
claude mcp add godot --scope user -- python <REPO>/Gohot_bridge_mcp/addons/godot_mcp/server.py
# 或安装后：
claude mcp add godot --scope user -- godot-bridge-mcp
```

验证：`claude mcp list` 应出现 `godot: connected`。

## Claude Desktop

`claude_desktop_config.json`（macOS：`~/Library/Application Support/Claude/`，
Windows：`%APPDATA%/Claude/`）：

```json
{
  "mcpServers": {
    "godot": {
      "command": "python",
      "args": ["<REPO>/Gohot_bridge_mcp/addons/godot_mcp/server.py"]
    }
  }
}
```

## Cursor

`~/.cursor/mcp.json`（全局）或项目内 `.cursor/mcp.json`：

```json
{
  "mcpServers": {
    "godot": {
      "command": "python",
      "args": ["<REPO>/Gohot_bridge_mcp/addons/godot_mcp/server.py"],
      "env": {
        "GODOT_MCP_PROJECT": "<ABS_PATH_TO_GODOT_PROJECT>"
      }
    }
  }
}
```

`GODOT_MCP_PROJECT` 可省略——服务端会从当前目录向上查找 `.godot/mcp_bridge.json`。

## Codex

`~/.codex/config.toml`：

```toml
[mcp_servers.godot]
command = "python"
args = ["<REPO>/Gohot_bridge_mcp/addons/godot_mcp/server.py"]
# 可选：固定端口与 token
# env = { GODOT_MCP_PORT = "8765", GODOT_MCP_TOKEN = "..." }
```

## OpenCode

`opencode.json`（项目根）：

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "godot": {
      "type": "local",
      "command": ["python", "<REPO>/Gohot_bridge_mcp/addons/godot_mcp/server.py"],
      "enabled": true
    }
  }
}
```

## Cline (VS Code)

`cline_mcp_settings.json`：

```json
{
  "mcpServers": {
    "godot": {
      "command": "python",
      "args": ["<REPO>/Gohot_bridge_mcp/addons/godot_mcp/server.py"],
      "disabled": false
    }
  }
}
```

---

## 环境变量

| 变量 | 作用 |
|---|---|
| `GODOT_MCP_PROJECT` | Godot 工程根目录（用于找 `.godot/mcp_bridge.json`） |
| `GODOT_MCP_PORT` | 强制端口，跳过自动发现 |
| `GODOT_MCP_TOKEN` | 强制 token（插件关闭鉴权时可留空） |
| `GODOT_MCP_HANDSHAKE` | 直接指定握手文件路径 |

优先级：显式参数 > 环境变量 > 向上查找握手文件 > 扫描 `8765–8784`。

## 多项目并行

每个 Godot 工程会写自己的 `.godot/mcp_bridge.json`，端口自动错开。
在客户端里为每个项目建一个 server 条目，并设置 `GODOT_MCP_PROJECT` 指向对应工程即可。

## 手动验证连接

```bash
python <REPO>/Gohot_bridge_mcp/addons/godot_mcp/server.py --version
python <REPO>/Gohot_bridge_mcp/addons/godot_mcp/server.py   # 直接运行，stdio 等待客户端
```

用 MCP Inspector：

```bash
npx @modelcontextprotocol/inspector python <REPO>/Gohot_bridge_mcp/addons/godot_mcp/server.py
```

---

## 2.1.0 — mcp.json 迁移示例与 --transport

### 从 2.0.x 配置迁移

旧的 stdio 配置无需修改即可工作（协议仍是 2.0，工具名不变）。若要使用新能力，
只需在 `env` 中增加门控/传输变量：

```json
{
  "mcpServers": {
    "godot": {
      "command": "python",
      "args": ["<REPO>/Gohot_bridge_mcp/addons/godot_mcp/server.py"],
      "env": {
        "GODOT_MCP_PROJECT": "<ABS_PATH_TO_GODOT_PROJECT>",
        "GODOT_MCP_TOOLSETS": "core,edit,runtime,blender",
        "GODOT_MCP_BLENDER_TOKEN": "<ADDON_TOKEN>"
      }
    }
  }
}
```

`GODOT_MCP_TOOLSETS` 可省略（默认 Godot 三组开、blender 关）。`blender_run_python`
还需额外 `GODOT_MCP_BLENDER_PYTHON=1`（双重 opt-in，默认不要开）。

### 传输 ABI

服务端默认 `stdio`。可用 `--transport` 指定其它传输；`--http` 仍可用但已弃用：

```bash
godot-bridge-mcp --transport stdio                 # 默认
godot-bridge-mcp --transport http --port 8000      # streamable-http
godot-bridge-mcp --transport sse                   # SSE（SDK 不支持时回退 http）
godot-bridge-mcp --http 127.0.0.1:8000             # 旧别名，等价于 --transport http
```

- HTTP/SSE 客户端把 `command/args` 换成对应的 `url`（如 `http://127.0.0.1:8000/mcp`）。
- 端口可用 `--port`、`GODOT_MCP_HTTP_PORT` 或 mcp.json 的 `port` 配置；
  优先级 CLI > env > mcp.json > 默认。
- `--schema` 打印全部类型化 JSON schema（单行），供客户端生成工具定义。

### 新增环境变量速查

| 变量 | 作用 |
|---|---|
| `GODOT_MCP_TOOLSETS` | 工具组选择（逗号分隔） |
| `GODOT_MCP_TRANSPORT` / `GODOT_MCP_HTTP_HOST` / `GODOT_MCP_HTTP_PORT` | 传输配置 |
| `GODOT_MCP_RUNTIME=1` | 导出构建中放行 autoload 运行时桥 |
| `GODOT_MCP_BLENDER_HOST` / `GODOT_MCP_BLENDER_PORT` / `GODOT_MCP_BLENDER_TOKEN` | Blender addon 连接 |
| `GODOT_MCP_BLENDER_PYTHON=1` | `blender_run_python` 第二重 opt-in |
