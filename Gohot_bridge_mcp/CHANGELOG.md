# Changelog

## 2.1.0 — 2026-12-12

Godot 4.8 升级 + Blender 桥 + 可插拔 connector 基座。协议握手仍为 `2.0`
（与产品版本解耦），74 个既有 `godot_*` 工具、17 个错误码与 129 个原有 pytest 全部保留。

### 新增

- **EditorDock 跨版本适配**（`ui/editor_dock_adapter.gd`）：Godot 4.6+ 使用
  `EditorDock`（`default_slot=8` / `available_layouts=5`，`ClassDB.instantiate` +
  `call("add_dock"/"remove_dock")`），4.3–4.5 自动回退 bottom panel；
  dock 开关 / 图标 / 槽位 / 布局可由 `mcp_bridge/dock_*` 项目设置配置。
- **toolset 门控**：`core` / `edit` / `runtime` / `blender` 四组；Godot 三组默认开，
  `blender` 组默认关，`blender_run_python` 双重 opt-in。开关优先级
  CLI `--toolset` > `GODOT_MCP_TOOLSETS` > mcp.json > manifest 默认。
- **统一信封 `{ok, data, error}`**：成功新增 `data` 且保留原顶层字段；错误 `data=null`；
  失败载荷新增 `error.category`（`environment`/`version`/`operation`/`parse`），
  Python `errors.py` 与 Godot `core/errors.gd` 同步，17 个 code 值不变。
- **传输 ABI**：`--transport {stdio,http,sse}`（默认 stdio），`--http` 降级为 deprecated
  别名，`--toolset`、`--schema`；公开退出码 127(environment)/124(environment)/
  3(version)/4(operation)/5(parse)；stdout 仅单行 JSON，诊断走 stderr。
- **Connector 基座**：manifest 动态发现（`server/connectors/manifests/*.json`）、
  `ConnectorAdapter` 抽象基类、`ConnectorRegistry` 动态注册/probe；新增 connector
  只需填 manifest。附 Git/LFS 文档级模板（仅只读三件套，无写操作）。
- **`node_patch` 聚合工具**：一次 RPC 编排多 patch，Godot 侧单个 `create_action/commit_action`
  包住多次原子写，一次撤销全量还原，复用既有 undo 机制。
- **blender / pipeline 预留分支**：`pipeline_import_asset` 资产闭环（export→refresh→import）
  与失败阶段标注；中立能力别名 `get_capabilities`（保留 `godot_get_capabilities`）。

### 变更

- 产品版本升 `2.1.0`；`PROTOCOL_VERSION="2.0"` / `SCHEMA_VERSION=1` 保持不变。
- autoload `McpRuntime` 使用导出安全矩阵：`Engine.is_editor_hint()` 仅挡编辑器进程，
  `OS.has_feature("editor")` + `GODOT_MCP_RUNTIME=1` 判导出构建（导出默认拒绝，env 放行）。
- 新增依赖 `pydantic>=2.0,<3`；缺失时优雅降级（`--schema` 用内置字典兜底）。

### 移除

- 删除 v1 遗留、不加载且含旧 `add_control_to_bottom_panel` 的
  `addons/godot_mcp/GodotBridgeWebSocket.gd` 及其 `.uid`（确认无外部代码引用）。

### Blender 桥接（阶段 2）

- **addon 骨架**（`addons/blender_mcp/`）：启用插件才监听回环 TCP；首帧 token 握手；
  socket 线程只收发/入队，`bpy` 调用全部由 `bpy.app.timers` 主线程泵执行；
  兼容 Blender 3.x/4.x/5.x（`compat.py` 版本门控，放弃 2.79）。
- **ops 五件套**：`get_scene`/`create_object`（读不 push、写单次 `undo_push`）、
  GLB 优先 + glTF 目录可选导出（显式写入 axis/scale/texture mode）、GPUOffScreen
  视口截图（headless 不可用）、单/批量材质赋值（单 work unit 单 undo action）、
  双重 opt-in 的 `run_python`（stderr 审计 + 输出截断）。
- **`BlenderAdapter` + `blender_*` 工具**：TCP+token+JSON-RPC 线协议壳，错误按
  environment/version/operation/parse 四类映射；Python 侧零 `import bpy`；
  `probe()` 走只读 `get_scene`，addon 未启用显示 unavailable + environment。

### 测试与文档

- 新增契约与增量测试：`test_ci_breaking_guard`（10 项 breaking API + 禁止 dock API 0 命中）、
  `test_toolsets`、`test_envelope_category`、`test_transport`、`test_node_patch`、
  `test_connector_manifest`、`test_blender_bridge`、`test_pipeline`；新增 `fake_blender`
  夹具；原 129 用例语义保留。
- 文档：`PROTOCOL.md` 只追加附录（toolset/category/exit-code/Blender 线协议/capabilities），
  2.0 主体未改；新增 `docs/connectors.md`；`architecture`/`clients`/`tools`/`recipes`
  与两份 README 同步 2.1.0 与 Blender 段落。

### Godot 4.8 breaking API 核查

- 10 项 4.8 breaking API（codeLens/colorPresentation/foldingRange/Dictionary[
  /astc_format/compress_from_channels/orientation_changed/`GDScriptTextDocument`/
  `_has_main_screen`/`get_editor_main_screen`）静态扫描 0 命中；无 `EditorDock.DOCK_SLOT_*`
  硬编码、无 `add_control_to_dock`。由 `tests/test_ci_breaking_guard.py` 固化。

## Unreleased

### 新增

- **图形化安装器**（`installer/`）：选择 Godot 工程 → 复制插件 → 自动启用 →
  建独立 venv 装依赖 → 写入所选客户端配置。支持拖拽工程目录预填；三平台产物由
  `.github/workflows/release-installers.yml` 构建。
- 安装器命令行模式：`python -m installer --headless --project <工程> --client claude`
  与卸载 `--uninstall`，便于脚本化与 CI 验证。

## 2.0.0 — 2026-11-14

首个可用版本。v1 因 MCP Python SDK 2.x 将 `FastMCP` 改名为 `MCPServer` 而无法启动，
本次为完整重写，保留全部 v1 工具名与协议语义。

### 修复

- **无法启动**：`from mcp.server.fastmcp import FastMCP` 在 `mcp>=2.0` 下 ImportError。
  现同时兼容 `mcp.server.MCPServer`（2.x）与 `mcp.server.fastmcp.FastMCP`（1.x）。
- **属性类型损坏**：`JSON.stringify` 把 Vector/Color 等退化为不可解析字符串。
  新增双向值编解码（17 类），编解码失败返回 `1004`，不再静默写 0。
- **`execute_script` 失效**：多行代码缩进错误、动态脚本非 `@tool` 导致
  "placeholder instance"、返回值不可序列化。已重写包装器与返回值降级。
- **撤销无效**：v1 未接 `EditorUndoRedoManager`。v2 每个写工具 = 一个 undo action。
- **无保存/场景管理**：新增场景打开、新建、保存、另存、未保存标记。
- **端口硬编码**：改为自动探测（8765 起，冲突递增），并写入握手文件。

### 新增

- 74 个 MCP 工具，覆盖场景/节点/属性/信号/脚本/资源/文件/编辑器/运行时/文档。
- 运行时试玩：运行/停止、游戏日志、截图（PNG base64）、键鼠与 Input action 模拟、
  游戏内 `eval`、游戏内节点树。通过自动注册的 `McpRuntime` autoload 连接编辑器。
- 零配置：自动 token（`Crypto` 生成并持久化）、握手文件 `.godot/mcp_bridge.json`、
  Python 侧 env → 文件 → 端口扫描三级发现。
- 多客户端、首帧鉴权、空闲回收、请求日志环形缓冲。
- Dock 面板：状态灯、端口/自动启动、token 复制、5 种客户端配置一键复制、实时调用日志。
- 结构化错误：`code / message / hint / context / trace`，17 个错误码（见 `PROTOCOL.md`）。
- 协议 2.0：`group.action` 命名、legacy 别名、`get_capabilities` 能力发现。
- 测试：129 个用例，含假 Godot 服务、真机 headless 集成、撤销/重做与越界安全断言。

### 变更

- 插件入口由 `GodotBridgeWebSocket.gd` 改为 `plugin.gd`（旧文件保留但不加载）。
- Python 服务端拆分为 `server/` 包；`addons/godot_mcp/server.py` 保留为兼容入口。
- 最低 Godot 版本 4.3（`EditorInterface` 单例）。

### 已知限制

- `node.call` 与游戏内 `eval` 的副作用无法自动生成 undo 反向操作。
- headless 环境无法截图（返回 `1008` 并说明原因）。
- 运行时请求在编辑器主线程同步等待，`runtime.run` 最长阻塞 20 秒。
- 信号工具默认过滤编辑器内部连接（`@` 节点），可用 `include_internal` 打开。
- `undo_history` 依赖 `UndoRedo.get_action_name()`，部分 4.3/4.4 版本只暴露当前动作名。
