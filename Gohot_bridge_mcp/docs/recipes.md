# 实战配方 / Recipes

每个配方都是可以直接粘给 AI 的一句话，后面列出它应该调用的工具链，方便你判断 AI 是否走对了路。

## 1. 从零搭一个可运行的 2D 角色

> 新建 `res://scenes/player.tscn`，根节点 CharacterBody2D 命名 Player，加 Sprite2D 和
> CollisionShape2D（胶囊 16×32），挂一个 `player.gd`，实现左右移动和跳跃，速度 300，
> 跳跃初速 -450，最后保存并运行给我看日志。

工具链：`godot_create_scene` → `godot_add_node` ×3 → `godot_set_properties` →
`godot_create_script` → `godot_attach_script` → `godot_save_scene` → `godot_run_scene` →
`godot_get_game_logs`。

要点：让 AI 先 `godot_list_properties` 看 `CollisionShape2D.shape` 的当前类型，再写
`{"__gd":"Object","class":"CapsuleShape2D","path":""}` 这类引用值；直接写裸字符串会得到 1004。

## 2. 批量铺 50 个道具，且一把撤销

> 在当前场景的 Props 节点下创建 50 个 Sprite2D，命名 Coin_01…Coin_50，按 10×5 网格摆放，
> 间距 64，全部加到 group "coins"。做完先别保存。

工具链：`godot_find_nodes` 确认 `Props` 存在 → `godot_add_node` ×50（每次一个 undo step）。

注意：当前版本没有「批量单 action」工具，50 次调用 = 50 次 `Ctrl+Z`。如果不满意，
直接让 AI 调 `godot_find_nodes(group="coins")` 再逐个 `godot_delete_node`，或者用
`godot_execute_script` 一次性清理（该操作不可撤销）。

## 3. 让 AI 自己定位并修复运行时报错

> 运行当前场景，读到第一条报错后，定位对应脚本和行号，修掉它，再运行一次确认没有新报错。

工具链：`godot_run_scene` → `godot_get_game_logs(level="error")` →
`godot_read_script` / `godot_search_files` → `godot_check_script` → `godot_write_script` →
`godot_stop_scene` → `godot_run_scene`。

要点：`godot_write_script` 会触发编辑器重载；改完先 `godot_check_script` 再写，能避免把
工程改成编译不过的状态。

## 4. UI 改完截图验收

> 把 HUD 的血条改成红色圆角、宽度 240，锚点右上角，边距 24，然后运行游戏截图给我。

工具链：`godot_find_nodes(type="ProgressBar")` → `godot_set_properties` →
`godot_run_scene` → `godot_take_screenshot(max_size=1280)`。

要点：截图必须在有渲染的环境运行；headless 会返回 `1008`，提示「no frames」。

## 5. 查 Godot API 再动手

> CharacterBody2D 的 move_and_slide 在 4.7 里签名是什么？floor_snap_length 默认值多少？

工具链：`godot_get_class_info("CharacterBody2D")` → 读 `methods` / `properties`。

比让模型凭记忆写 API 更可靠，尤其是 4.5→4.7 之间改过默认值的属性。

## 6. 安全地改项目设置

> 把物理引擎切到 Jolt，重力改成 980，改完告诉我改了哪些 key。

工具链：`godot_get_project_settings(prefix="physics")` → `godot_set_project_setting`。

要点：写设置会 `ProjectSettings.save()`，属于全局副作用，建议先读再写；这类操作不进 undo 栈。

## 7. 多客户端协作

> （两个人同时连着同一个编辑器）

- 每个客户端独立连接、独立 `client_id`，日志里能区分。
- 但 undo 历史是编辑器全局的：A 的撤销可能撤掉 B 刚做的操作。多人同时改同一场景时，
  建议约定「一人写、一人读」。

---

## 8. Blender → GLB → Godot 一键导入（2.1.0）

> 我在 Blender 里做好了 `hero` 模型，导出 GLB 到 `res://assets/hero.glb`，
> 刷新并导入到 Godot，告诉我每一步是否成功。

开启 `blender` 工具组后，工具链：

`pipeline_import_asset(target_path="res://assets/hero.glb", preset="glb")` 内部执行三段：

1. `export` — Blender 导出 GLB（axis Y-up、scale、贴图模式写入返回值）；
2. `godot_refresh` — `refresh_and_import(path, scan=true)` 扫描文件系统；
3. `import` — `refresh_and_import(path, scan=false)` 确认导入。

返回值形如：

```json
{
  "ok": true,
  "data": {
    "steps": [{"stage":"export","status":"ok","detail":{…}}, …],
    "failed_stage": null,
    "asset_path": "res://assets/hero.glb",
    "imported": true,
    "resource_path": "res://assets/hero.glb"
  },
  "error": null
}
```

### 失败阶段排查

| `failed_stage` | 含义 | 排查 |
|---|---|---|
| `export` | Blender 未导出 | addon 是否启用？token/端口是否正确？模型路径可写？错误 `category` 通常是 `environment` 或 `operation`。 |
| `godot_refresh` | Godot 未扫描到文件 | 编辑器是否运行、插件是否启用？GLB 路径对 Godot 可见（同机同项目）？通常 `environment`。 |
| `import` | Godot 导入失败 | 文件是否损坏 / 格式不受支持？看编辑器 Import 日志；可能 `operation`。 |

- 任一步失败即停止后续步骤，并在 `data.failed_stage` 与顶层 `error` 中说明；
  **没有跨应用原子回滚**（P1 补偿钩子仅为接口位）。
- P0/P1 只在 Godot 侧刷新/导入资源，**不会把节点挂到场景树**；如需摆放模型，
  导入成功后另用 `godot_add_node` + 设置 `mesh`/`resource` 属性。

## 9. 批量节点单步撤销（node_patch）

> 在 Props 下加 3 个 Coin 并设 visible=false，一次撤销全部还原。

工具链：

`node_patch(patches=[{op:add_node,...}, {op:set_property,...}, ...], action_name="batch")`

一次 RPC 完成，Godot 侧一个 `create_action/commit_action`，**一次 `godot_undo` 全量还原**。
（对比配方 2 中 50 次 `godot_add_node` = 50 个 undo action；批量场景优先用 `node_patch`。）

## 10. headless Blender 离线导出

> 没有界面时也要能从 Blender 导出 GLB 供 Godot 导入。

`blender -b <file.blend> --python <addon 导出脚本>` 可离线导出；此环境无帧缓冲，
`blender_viewport_screenshot` 会返回 unavailable（operation 错误，语义等同 1008）。
`blender_run_python` 默认关闭，离线脚本请直接在 Blender 命令行执行，无需走该工具。
