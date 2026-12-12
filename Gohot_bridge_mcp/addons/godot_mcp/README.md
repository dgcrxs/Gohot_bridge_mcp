# Godot Bridge MCP (addon) — 2.1.0

这是 Godot 侧插件本体（纯 GDScript，零第三方依赖），产品版本 2.1.0、协议仍为 2.0。完整文档、客户端配置与工具参考见
仓库根目录的 [README](../../README.md)、[docs/clients.md](../../docs/clients.md)、
[docs/tools.md](../../docs/tools.md)。

## 最低版本与 EditorDock

- **最低版本 Godot 4.3**；**Godot 4.8 提供完整能力**。
- Godot **4.6+** 使用 `EditorDock`（experimental）：通过 `ClassDB.instantiate("EditorDock")` +
  `call("add_dock"/"remove_dock")` 挂载，`default_slot=8` / `available_layouts=5`，
  标题/图标/槽位/布局可用 `mcp_bridge/dock_*` 项目设置配置。
- Godot **4.3–4.5** 自动回退到底部面板（bottom panel）。所有版本均**不**使用
  `EditorDock.DOCK_SLOT_*` 硬编码，也不使用 `add_control_to_dock`。

## 安装

1. 将本目录（`addons/godot_mcp`）复制到你的 Godot 工程 `addons/` 下。
2. 项目 → 项目设置 → 插件 → 启用 **Godot Bridge MCP**。
3. 面板出现 **MCP Bridge**（4.6+ 为 EditorDock，旧版为底部面板），状态灯变绿即监听成功
   （默认 `127.0.0.1:8765`）。
4. 在 MCP 客户端里使用 `server.py`（仓库内）或 `godot-bridge-mcp` 命令连接。

## 面板

- **Status**：绿=已连接 / 黄=监听中无客户端 / 灰=停止
- **Port**：修改后点 *Apply port*，会写入 `project.godot` 并重启服务
- **Token**：自动生成，可复制；清空并应用可关闭鉴权
- **Client config**：选择客户端后 *Copy config*，直接粘贴到对应配置文件
- **Log**：最近 500 次调用的方法、耗时、错误码

## 设置项

`project.godot` 中：

```ini
[mcp_bridge]
port=8765
auto_start=true
auth_token="..."
```

## 兼容性

- Godot 4.3 – 4.8（4.8 完整能力；4.6+ EditorDock，4.3–4.5 底部面板）
- 仅监听回环地址；默认首帧鉴权
- 写操作接入 `EditorUndoRedoManager`，一次工具调用 = 一次 `Ctrl+Z`；
  `node_patch` 一次 RPC 内多次原子写共用单个 undo action
- 运行时试玩会自动注册 `McpRuntime` autoload（禁用插件时若由本插件添加则移除）

## 导出构建与 GODOT_MCP_RUNTIME

`McpRuntime` autoload 面向**游戏进程**。导出构建默认**不监听**，需显式设置环境变量
`GODOT_MCP_RUNTIME=1` 放行；编辑器内运行按 D07/D08 矩阵判定
（`Engine.is_editor_hint()` 仅挡编辑器进程自身）。详见仓库
[README 安全模型](../../README.md#安全模型--security-model)。

## 统一错误与信封

所有工具返回 `{ok, data, error}`；失败 `data=null` 且 `error.category` ∈
`environment|version|operation|parse`（17 个错误码值不变）。协议契约见
[PROTOCOL.md](../../PROTOCOL.md)。
