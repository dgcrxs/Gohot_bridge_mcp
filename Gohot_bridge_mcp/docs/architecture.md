# 架构说明 / Architecture

## 进程与链路

```mermaid
flowchart LR
  C[MCP Client<br/>Claude Code / Cursor / Codex / OpenCode / Cline]
  S[Python Server<br/>server/]
  W[WS Server<br/>core/ws_server.gd]
  R[Router<br/>core/rpc_router.gd]
  O1[editor_ops<br/>scene/node/prop/signal/editor]
  O2[resource_ops<br/>script/res/file/fs]
  O3[docs_api + execute_ops]
  O4[runtime_ops]
  G[runtime/mcp_runtime.gd<br/>autoload in game process]
  D[debugger_capture<br/>EditorDebuggerPlugin]

  C -- stdio --> S
  S -- WebSocket 127.0.0.1:8765 --> W
  W -- auth + JSON-RPC --> R
  R --> O1
  R --> O2
  R --> O3
  R --> O4
  O4 -- WebSocket 127.0.0.1:8766 --> G
  G -- print/error --> D
  D --> O4
```

## 端口与发现

| 项 | 值 |
|---|---|
| 编辑器端口 | `8765` 起，冲突时 +1 递增（最多 20 次） |
| 运行时端口 | 编辑器端口 + 1，同样递增 |
| 握手文件 | `<project>/.godot/mcp_bridge.json` |
| 发现顺序 | 显式参数 → 环境变量 → 向上查找握手文件 → 扫描 `8765–8784` |

握手文件字段：`schema / protocol / port / runtime_port / token / pid / project_path /
project_name / godot_version / started_at`。

## 一次写调用的生命周期

```mermaid
sequenceDiagram
  participant C as MCP Client
  participant P as Python Bridge
  participant W as WS Server
  participant R as Router
  participant O as editor_ops
  participant U as EditorUndoRedoManager

  C->>P: godot_set_property(path, property, value)
  P->>W: {"method":"prop.set","params":{...}}
  W->>R: dispatch (已鉴权)
  R->>O: handle("prop.set", params)
  O->>O: decode(value, typeof(old)) → 失败 1004
  O->>U: create_action("MCP: prop.set …")
  O->>U: add_do_property / add_undo_property
  O->>U: commit_action()  （自动执行 do）
  O-->>R: {old, new}
  R-->>W: {result, elapsed_ms}
  W-->>P: text frame
  P-->>C: {"ok": true, "old": …, "new": …}
```

失败路径：参数/类型/路径错误在 `commit_action()` 前返回，场景保持原状；协议层错误带
`code / message / hint / context / trace`。

## 值编解码

- 原生 JSON（null/bool/int/float/string/array/dict）原样通过。
- Godot 类型编码为 `{"__gd":"Vector2","x":1,"y":2}`。
- 解码接受 `__gd` 精确形式、`"Vector2(1, 2)"`、`"(1, 2)"`、`"1,2"`、`[1,2]`、
  `"#ff0000"`、`"red"`、数字/布尔字符串。
- **不可解析即失败（1004）**，绝不静默变为 0。
- 对象引用只记录 `class + path`，不递归节点/资源图；深度上限 32。

## 运行时桥

1. 插件启用时注册 autoload `McpRuntime`（仅当项目未定义；禁用时若由插件添加则移除）。
2. 游戏进程启动后读取握手文件，作为 WebSocket 客户端连接 `runtime_port`，首帧 `auth`。
3. 编辑器侧把 `runtime.*` 请求转发给游戏；游戏侧执行后回包。
4. 编辑器主线程同步等待（数据 3s、截图 5s、eval 8s、run 20s），超时返回 `1010`。
5. 截图：`get_viewport().get_texture().get_image()` → 降采样 → PNG → base64。
6. 输入：`Input.parse_input_event`、`Input.action_press/release`，按序 `await` 帧与延时。

## 文件职责

| 文件 | 职责 |
|---|---|
| `plugin.gd` | 生命周期、设置、UI 装配、autoload、`_process` 轮询 |
| `core/ws_server.gd` | TCP/WS 多客户端、鉴权、空闲回收、日志环 |
| `core/rpc_router.gd` | 方法表、system 方法、legacy 映射、模块工厂 |
| `core/value_codec.gd` | 17 类值双向编解码 |
| `core/editor_ops.gd` | 场景/节点/属性/信号/编辑器操作 + undo |
| `core/resource_ops.gd` | 脚本/资源/文件/搜索 + 路径越界校验 |
| `core/execute_ops.gd` | GDScript 片段执行（`@tool` 包装、结果编码） |
| `core/runtime_ops.gd` | 运行时端口服务、请求泵、日志合并 |
| `core/debugger_capture.gd` | 捕获游戏 print/error |
| `runtime/mcp_runtime.gd` | 游戏进程内 RPC 服务端、截图/输入/eval |
| `ui/dock_panel.gd` | 状态、端口、token、客户端配置、日志 |

## 安全边界

- 仅监听 `127.0.0.1`；默认 token 鉴权，失败 `close(4001)`。
- 文件路径仅允许 `res://`、`user://`，且简化后必须仍在项目内；越界 `1005`。
- 不执行来自网络的任意系统命令；`execute.gdscript` 在临时节点内运行且随场景销毁。
- 手柄/输入模拟只作用于游戏进程，不影响编辑器。

---

## 2.1.0 — Connector 基座与双端拓扑

### 分层

```
MCP Client
  └─ Python Server (server/)
       ├─ registry.tool()        ← 统一注解 + 错误塑形 + {ok,data,error}
       ├─ toolsets.*             ← 四组门控（core/edit/runtime/blender）
       ├─ connectors/registry    ← 扫描 manifests/*.json 动态发现
       │    ├─ GodotAdapter      → bridge.rpc_call → Godot EditorPlugin (WS 8765)
       │    └─ BlenderAdapter    → 回环 TCP 9876 → Blender addon (主线程 timer 泵)
       └─ connectors/pipeline    → export → godot_refresh → import
```

### Adapter 纪律（V5）

- `ConnectorAdapter` 抽象基类声明 `connect/disconnect/rpc/probe/capabilities/wrap_error/describe`；
  每个 connector 由 `manifest.adapter` 点分路径动态导入，**新增 connector 只填 manifest**，
  不动 server 主注册代码（`git-lfs.template.json` 即验证样例）。
- Adapter 是纯协议壳：`rpc()` 不 mutate 目标应用、不自定义返回外壳；错误映射四类
  `environment/version/operation/parse`；`probe()` 只用只读方法。
- Python 侧 adapter **从不 import bpy**；所有 Blender 写操作在 addon 主线程执行。

### 双端拓扑

```
Godot 端:  MCP Client → WS → EditorPlugin → core ops → EditorUndoRedoManager
Blender 端: MCP Client → TCP → addon socket thread → queue → bpy.app.timers → bpy ops
跨端:      pipeline_import_asset 串起 Blender GLB 导出 → Godot refresh_and_import
```

两栈 undo **独立**，不承诺跨应用原子回滚；失败以 `data.steps[]` + `data.failed_stage`
+ 顶层 `error` 表达，P1 补偿钩子仅留接口位。

### 信封与门控

- 所有工具返回 `{ok, data, error}`；成功保留原顶层字段，`data` 为其别名；
  失败 `data=null` 且 `error.category` ∈ 四类。
- `tool()` 装饰器在注册时查询 `is_enabled(name)`，关闭的组其工具根本不注册、不可调用。

## 文件职责（2.1.0 新增）

| 文件 | 职责 |
|---|---|
| `server/toolsets.py` | 四组门控、优先级解析、双重 opt-in |
| `server/schemas.py` | pydantic 类型化 model + `--schema`（缺依赖时降级） |
| `server/connectors/{base,manifest,registry}.py` | connector 基座 / manifest 校验 / 动态发现注册 |
| `server/connectors/{godot,blender}.py` | 两端 adapter（协议壳） |
| `server/connectors/pipeline.py` | 跨端分步编排 + 失败阶段 + 补偿钩子 |
| `server/tools/{node_patch,blender,pipeline}.py` | 聚合补丁 / Blender 工具 / pipeline 工具 |
| `addons/godot_mcp/ui/editor_dock_adapter.gd` | EditorDock(4.6+) / bottom panel 双分支 |
| `addons/blender_mcp/*` | Blender addon：协议、socket、timer 泵、ops |
