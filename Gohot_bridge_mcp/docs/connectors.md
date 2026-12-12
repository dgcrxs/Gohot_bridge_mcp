# Connectors / 可插拔连接器

> 2.1.0 引入 connector 基座：一个外部系统 = 一个 JSON manifest + 一个 `ConnectorAdapter`
> 子类。新增 connector **不需要修改 server 主注册代码**——registry 在启动时扫描
> `server/connectors/manifests/*.json` 动态发现并注册。

## manifest 字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `name` | string | 小写蛇形标识（`godot` / `blender` / `git_lfs`…） |
| `version` | string | connector 自身版本（与产品版本独立） |
| `display_name` | string | capabilities 中展示名 |
| `toolset` | string | 所属工具组（`core`/`edit`/`runtime`/`blender`/`vcs`…） |
| `category` | enum | `engine`/`dcc`/`audio`/`vcs`/`pm`/`test-perf`/`build-release` |
| `access` | enum | `socket`/`file`/`cli`/`http`（**不是**用户的 `--transport`） |
| `adapter` | string | adapter 类的点分导入路径 |
| `risk` | enum | `read`/`write`/`destructive`（驱动默认开关） |
| `maturity` | enum | `stable`/`beta`/`experimental` |
| `capabilities` | object[] | `{name, annotations:{read_only,destructive,idempotent}, description}` |
| `credentials` | object | `{provider:env/token/keychain/none, env_key}`（V7 预留字段） |
| `timeout` | number | RPC 截止秒数 |
| `retry` | object | `{max_attempts, backoff}`（V8，仅 idempotent，预留） |
| `default_enabled` | bool | 默认开关（显式值优先于 risk 推导） |
| `probe` | object | `{method, interval}` 只读健康检查（V10） |

`*.template.json` 是文档模板：会被发现（可在 capabilities 中可见），但**永不实例化**。

## 加一个新 connector 的 6 步

1. 在 `server/connectors/manifests/` 放 `<name>.json`，填写上表必填字段。
2. 决定 `toolset` 与 `risk`：`read`/`write` 默认开，`destructive`/`experimental`
   默认关；破坏性 connector 必须显式 `default_enabled=false`。
3. 在 `server/connectors/<name>.py` 实现 `ConnectorAdapter` 子类，实现
   `connect` / `disconnect` / `rpc` / `probe`（可选覆盖 `capabilities` / `wrap_error`）。
   `rpc()` 只做协议壳：不 mutate 目标应用、返回普通 dict。
4. 在 `server/toolsets.py` 的 `GROUPS` 与 `TOOL_GROUPS` 登记工具组与工具→组映射；
   在 `server/tools/` 增加工具模块（用 `@tool(..., toolset="<group>")`）。
5. 若为外部进程连接器，遵循安全纪律：仅回环绑定、首帧鉴权、socket 线程不触
   目标 API、写操作单次 undo、错误映射四类 category。
6. 加 manifest 校验测试 + adapter 错误映射测试；跑 `pytest -q` 全绿。

`git-lfs.template.json` 即第 1–3 步的最小样例（adapter 路径故意指向不存在的模块，
因此只被发现、不会实例化）。

## Git / LFS 模板解读

- `toolset=vcs`、`category=vcs`、`maturity=experimental`、`default_enabled=false`。
- 只声明只读三件套 `vcs_status` / `vcs_log` / `lfs_ls_files`。
- `_disabled_write_capabilities_comment` 明确：**不声明** commit/push/lfs_migrate 等写操作；
  写操作只在 Phase 2 connector 中加入，且需显式默认关 + 人工确认。
- 复制该模板、填好 `adapter` 路径即可被 registry 发现，server 注册代码零改动。

## Phase 2 / Phase 3 路线图

| 阶段 | 范围 | 状态 |
|---|---|---|
| Phase 0 | 基座：connector manifest/registry/adapter、统一信封、toolset 门控 | ✅ 已实现 |
| Phase 1 | Godot 4.8 完整能力 + EditorDock + node_patch | ✅ 已实现 |
| Phase 1 | Blender 桥 P0（get_scene/create_object/export/pipeline）+ P1（截图/材质/run_python） | ✅ 已实现 |
| Phase 2 | Git/LFS（VQ3-B 仅模板）、V7 credentials、V8 retry、V13 maturity gating | 骨架字段/接口位，未实现 |
| Phase 3 | Unreal / Unity / FMOD / Perforce / Jira / CI 等多引擎连接器 | 规划中，未实现 |

V1–V6 + V10 为本期已落地的基座能力；V7–V9 / V11–V13 仅预留字段或接口位，
不宣称可用。新增 connector 一律遵循「manifest 驱动 + 协议壳 + 四类错误 + 门控默认关」
的纪律。
