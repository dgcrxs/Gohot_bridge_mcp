@tool
extends RefCounted

## EditorDockAdapter - version-guarded dock host for the MCP panel (PLAN §6.1).
##
## Godot 4.6+ uses the experimental `EditorDock` class (DOCK_SLOT_BOTTOM = 8):
##   * instantiate via `ClassDB.instantiate("EditorDock")` (never a typed parse-time
##     reference, so Godot 4.3-4.5 can still parse this script),
##   * set title / dock_icon / default_slot=8 / available_layouts=5 via `set()`,
##   * register through `call("add_dock", dock)` on the EditorPlugin.
##
## Godot 4.3-4.5 fall back to the classic bottom panel
## `add_control_to_bottom_panel` / `remove_control_from_bottom_panel` (D05).
##
## Hard rules (D04 / §9.5 / acceptance #5):
##   * NO enum constant from the EditorDock class is hard-coded (that would be a
##     parse error on Godot <4.6); the slot is the literal 8 instead.
##   * NO legacy "add control to dock" API is used (it does not exist here).
##   * Every 4.6+ call is guarded by hex >= 0x040600 and `has_method` /
##     `set()`-with-property checks for the experimental API.

const VERSION_4_6_HEX := 0x040600
## DOCK_SLOT_BOTTOM as a literal (D04): never reference the EditorDock enum.
const DOCK_SLOT_BOTTOM := 8
const DOCK_AVAILABLE_LAYOUTS := 5
const DOCK_TITLE := "MCP"

const SETTING_DOCK_ENABLED := "mcp_bridge/dock_enabled"
const SETTING_DOCK_ICON := "mcp_bridge/dock_icon"
const SETTING_DOCK_SLOT := "mcp_bridge/dock_slot"
const SETTING_DOCK_LAYOUTS := "mcp_bridge/dock_layouts"

## Owning EditorPlugin (provides add_dock / add_control_to_bottom_panel).
var _plugin: EditorPlugin = null
## The Control panel hosted by the dock.
var _panel: Control = null
## The EditorDock instance (4.6+ path only).
var _dock: Object = null
## True when the EditorDock path was taken (vs bottom-panel fallback).
var _uses_editor_dock := false
## True when add_dock succeeded (guards remove_dock).
var _dock_added := false
## True when add_control_to_bottom_panel succeeded (guards removal).
var _bottom_panel_added := false


func _init(plugin: EditorPlugin = null) -> void:
	_plugin = plugin


## Build and attach the dock. Returns true when the panel was attached.
func build(panel: Control) -> bool:
	_panel = panel
	if _panel == null or _plugin == null:
		push_warning("[MCP] dock adapter needs a panel and a plugin")
		return false
	# Hand title/icon metadata to the panel (non-breaking; see dock_panel.gd).
	if _panel.has_method("set_dock_metadata"):
		_panel.call("set_dock_metadata", _dock_title(), _dock_icon())
	if not _dock_enabled():
		print("[MCP] dock disabled by project setting, skipping UI")
		return false
	if _supports_editor_dock():
		if _build_editor_dock():
			return true
		# Experimental API missing at runtime -> fall through to bottom panel.
		push_warning("[MCP] EditorDock unavailable at runtime, using bottom panel")
	return _build_bottom_panel()


## Detach and free the dock. Idempotent.
func remove() -> void:
	if _uses_editor_dock and _dock != null:
		_remove_editor_dock()
	elif _bottom_panel_added and _panel != null and _plugin != null and is_instance_valid(_panel):
		if _plugin.has_method("remove_control_from_bottom_panel"):
			_plugin.call("remove_control_from_bottom_panel", _panel)
	# EditorDock path: _remove_editor_dock() frees the dock (and its panel child),
	# so is_instance_valid() keeps us from double-freeing here.
	if _panel != null and is_instance_valid(_panel):
		_panel.queue_free()
	_panel = null
	_dock = null
	_dock_added = false
	_bottom_panel_added = false
	_uses_editor_dock = false


## True when this engine exposes the 4.6+ EditorDock class.
func _supports_editor_dock() -> bool:
	var version := Engine.get_version_info()
	var hex := int(version.get("hex", 0))
	return hex >= VERSION_4_6_HEX and ClassDB.class_exists("EditorDock")


## Instantiate and register an EditorDock; false on any experimental-API gap.
func _build_editor_dock() -> bool:
	if not ClassDB.can_instantiate("EditorDock"):
		return false
	var dock: Object = ClassDB.instantiate("EditorDock")
	if dock == null:
		return false
	_dock = dock
	_uses_editor_dock = true

	# Experimental properties: only set() when the instance accepts the name,
	# so a changed 4.8 property set cannot cause a parse/runtime error.
	_set_if_valid(dock, "title", _dock_title())
	var icon: Texture2D = _dock_icon()
	if icon != null:
		_set_if_valid(dock, "dock_icon", icon)
	_set_if_valid(dock, "default_slot", _dock_slot())
	_set_if_valid(dock, "available_layouts", _dock_layouts())

	# 注册 EditorDock。Godot 4.8 的 EditorPlugin.add_dock 只接受 dock 一个参数
	# （ClassDB 探针 argc=1，arg type=Object）；槽位由上面的 default_slot 属性承载，
	# 不再作为第二个参数传入。
	# 关键顺序：先确认注册成功，再把 panel 挂进 dock。若先挂载而注册失败，
	# panel 会残留父节点，回退 bottom panel 时触发 "already has a parent" ERROR。
	var registered := false
	if _plugin.has_method("add_dock"):
		_plugin.call("add_dock", dock)
		registered = true
	elif dock.has_method("add_dock"):
		# 少数构建把 add_dock 暴露在 dock 自身（旧 fallback 分支）。
		dock.call("add_dock", _panel)
		registered = true
	if not registered:
		# 无可用注册 API：复位状态并释放临时 dock，保持 panel 干净供回退。
		_uses_editor_dock = false
		_dock_added = false
		_dock = null
		if is_instance_valid(dock):
			dock.free()
		return false

	_dock_added = true
	# 注册成功后再挂载 panel；dock.add_dock(_panel) 分支已挂载则跳过，避免重复挂载。
	if is_instance_valid(_panel) and _panel.get_parent() == null and dock.has_method("add_child"):
		dock.call("add_child", _panel)
	return true


## Remove a previously added EditorDock (guarded by add_dock success).
func _remove_editor_dock() -> void:
	if _dock_added and _plugin != null and _plugin.has_method("remove_dock"):
		_plugin.call("remove_dock", _dock)
	elif _dock != null and _dock.has_method("remove_dock"):
		_dock.call("remove_dock", _panel)
	if _dock != null and is_instance_valid(_dock):
		_dock.free()


## Classic bottom-panel fallback for Godot 4.3-4.5.
func _build_bottom_panel() -> bool:
	_uses_editor_dock = false
	if _plugin.has_method("add_control_to_bottom_panel"):
		_plugin.call("add_control_to_bottom_panel", _panel, _dock_title())
		_bottom_panel_added = true
		return true
	return false


## Set a property only when the object exposes it (experimental API guard).
func _set_if_valid(target: Object, property: String, value: Variant) -> void:
	if target == null:
		return
	for info in target.get_property_list():
		if String(info.get("name", "")) == property:
			target.set(property, value)
			return


# ------------------------------------------------------------------ settings
func _dock_enabled() -> bool:
	return bool(ProjectSettings.get_setting(SETTING_DOCK_ENABLED, true))


func _dock_slot() -> int:
	var slot := int(ProjectSettings.get_setting(SETTING_DOCK_SLOT, DOCK_SLOT_BOTTOM))
	if slot < 0 or slot > 15:
		return DOCK_SLOT_BOTTOM
	return slot


func _dock_layouts() -> int:
	var layouts := int(ProjectSettings.get_setting(SETTING_DOCK_LAYOUTS, DOCK_AVAILABLE_LAYOUTS))
	return layouts if layouts > 0 else DOCK_AVAILABLE_LAYOUTS


func _dock_title() -> String:
	return DOCK_TITLE


func _dock_icon() -> Texture2D:
	var path := String(ProjectSettings.get_setting(SETTING_DOCK_ICON, ""))
	if path.is_empty() or not ResourceLoader.exists(path):
		return null
	var resource: Resource = load(path)
	return resource as Texture2D if resource is Texture2D else null
