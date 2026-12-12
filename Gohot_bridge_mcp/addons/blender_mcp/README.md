# Godot Bridge MCP — Blender addon

Blender 3.x / 4.x / 5.x 的 MCP 桥接 addon。让 AI 客户端在单一 MCP server 上读取场景、创建对象、导出 GLB、以及（可选）受控执行 Python。**2.79 不支持**。

## 安装

1. 复制整个 `addons/blender_mcp/` 目录到 Blender 的 scripts/addons 目录，或压缩为 zip 后在 `Edit > Preferences > Add-ons > Install…` 安装。
2. 启用复选框 **Godot Bridge MCP**（仅在启用时才监听端口；禁用即停止）。
3. 在 addon preferences 中设置：
   - **Port**（默认 `9876`；可用 `GODOT_MCP_BLENDER_PORT` 覆盖）
   - **Auth token**（留空则关闭鉴权；建议设置，也可用 `GODOT_MCP_BLENDER_TOKEN` 覆盖）
   - **Enable blender_run_python**（默认关，见安全模型）

## 安全模型

- **仅回环**：socket 只绑定 `127.0.0.1`，不暴露到局域网。
- **首帧握手**：连接后首帧必须发送 `{"method":"auth","params":{"token":"..."}}`；token 不符立即断连并归为 `environment`。
- **双重 opt-in**：`blender_run_python` 危险能力必须同时打开 addon preference `enable_run_python` **和** 环境变量 `GODOT_MCP_BLENDER_PYTHON=1`；即便 blender 工具组已启用也不会自动放行。
- **主线程纪律**：socket 线程只收发与入队，所有 `bpy` 调用经 `queue.Queue` + `bpy.app.timers.register` 泵回主线程执行。
- **审计**：`blender_run_python` 的每次调用（含被拒绝）都写 stderr 审计行，绝不写 stdout。
- 与 Godot 侧 `OS.has_feature("editor")` 导出守卫是**不同**的概念：Blender 侧守卫是"addon 启用才监听"。

## 线程与 undo 纪律

- 读操作（`get_scene`）不 push undo；写操作（`create_object`/材质/`run_python`）每次工作单元 push **一个** `undo_push`，一次 Ctrl+Z 全量还原。
- Godot 与 Blender 各有独立 undo 栈；跨端 pipeline **不承诺**一键原子回滚，而是返回 `data.steps[]` 与 `data.failed_stage`。

## headless 用法（`blender -b`）

离线导出可用：`blender -b --python-expr "import bpy,sys; sys.path.append('<addons>'); ..."`。headless 会话中：
- GLB 导出、场景读取、对象创建均可用；
- `blender_viewport_screenshot` 在 capabilities 中标为 `unavailable`（无 GPU 视口），调用返回带 `1008` 语义的 operation 错误。

## 工具一览（blender 工具组，默认关闭）

| 工具 | 说明 | 风险 |
|---|---|---|
| `blender_get_scene` | 读取当前场景/对象列表（只读） | read |
| `blender_create_object` | 创建对象（写 + undo） | write |
| `blender_export_gltf` | GLB 优先 / glTF 目录可选导出 | write |
| `pipeline_import_asset` | Blender 导出 → Godot 导入编排 | write |
| `blender_run_python` | 受控 Python（双重 opt-in，默认关） | destructive |

启用 blender 工具组：`--toolset core,edit,runtime,blender` 或 `GODOT_MCP_TOOLSETS=core,edit,runtime,blender`。

## 线协议

JSON-RPC 2.0 风格 over TCP，换行 `\n` 分帧。详见 `PROTOCOL.md` 附录 B。
