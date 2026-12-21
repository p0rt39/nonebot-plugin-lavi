# `nonebot_plugin_lavi` 包 — Agent 指南

Scope：`src/nonebot_plugin_lavi/`（Python 包根）。先读根 `AGENTS.md`。

## 子系统职责边界

- `__init__.py`：NoneBot 集成——`__plugin_meta__`、scoped config、插件数据目录、`/lavi`
  与 `/lavireview` matcher 注册。命令与生命周期钩子只在这里注册，实现留在子模块。
- `config.py`：`Config`、`ScopedConfig`（含 `history_limit`）与 `TextConfig`（dotenv 前缀
  `LAVI__`，文案模板在 `LAVI__TEXT__...`）。模板的必填占位符由 Pydantic 校验。配置默认值
  **必须与 `../../README.md` 配置表保持一致**——修改默认值的同一时间更新 README 表格。
- `protocol.py`：跨子模块共享的领域模型、决策上下文、`Algorithm` 元数据（稳定 `name`
  与可选 `display_name`）、选择器/计算器类型、`Explanation`/`Decision` 结果、逐轮算法
  身份 `AlgorithmUse`、持久化用 `DecisionRecord`（`options` 任意候选、`winner_index` 与
  旧版 `affirmative_wins` 兼容字段、`winning_index`/`used_algorithms` 派生属性、
  `round_algorithms` 多算法序列与模型校验）、算子计量与种子派生。不得反向 import 插件
  入口或算法包。
- `decision.py`：`/lavi` 参数解析（空白切分、首字段算法名覆盖、单字段未知回退、2 候选
  与 3+ 候选）及多轮逻辑 A 编排（3 项重叠分组、奇数中心归属+选组、偶数对半分组、最终
  二选一），每轮以该轮上下文调用选择器（固定算法保持一致，`random` 每轮独立选择）、
  为后续裁决轮次确定性派生子上下文、逐次累计算法算子数、记录逐轮算法并生成逐轮详细
  步骤，产出带全部候选、原序胜方索引、首轮标量字段与逐轮算法、算子数与可选演算步骤的
  `Decision`；不依赖 NoneBot，也不内置占卜算法。
- `selector.py`：算法注册表校验、可用算法枚举与固定/随机选择策略；不执行算法、不采样熵。
- `command.py`：`/lavi` 与 `/lavireview` 处理函数，接收参数、历史存储与默认选择器，按
  解析结果决定是否构建单次算法选择器，记录 `options`/`winner_index`/
  `affirmative_wins` 与多算法时的 `round_algorithms`，简洁首行使用 `decider_label`
  （多算法显示 `N 种算法`），复查按记录算法序列重放并按 `winning_index`/
  `operator_count`（多算法另核对逐轮算法序列）核对；`handle_lavi()` 与
  `handle_review()` 都返回 `DecisionReply`（简洁首条与可选详细内容），不得持有
  `Matcher` 或 import 插件入口。
- `storage.py`：把最近 N 条 `DecisionRecord` 原子滚动保存到 `data_dir/history.json`；
  跨进程文件锁、整文件校验、写失败不覆盖原件；查询只读当前窗口。
- `render.py`：把决策答案、详细步骤与复查结果渲染为适配器无关的多行展示文本（复查摘要
  按 `winning_index` 定位第 N 项、详情列出全部候选与单/多算法信息、复算块首行使用
  `decider_label`）；行模板来自 `TextConfig`，`render_answer()` /
  `render_review_summary()` 生成首条内容，`render_details()` /
  `render_review_details()` 单独生成转发块；不参与决策，也不采样熵。
- `forward.py`：OneBot V11 合并转发工具——构造自定义节点，按群/私聊调用专用 API；仅在
  OneBot V11 目标上发送，其他适配器返回未发送并由调用方改发普通消息。适配器为可选依赖，
  模块导入不依赖它。
- `decider_algorithms/`：每个算法一个文件，导出 `ALGORITHM`；`__init__.py` 是显式注册表。
  算法必须同步、纯函数化，只读 `DecisionContext`，不得访问 NoneBot、网络、文件或全局
  `random`。算法可提供 `explain(context)` 返回 `Explanation(answer, steps)`，并挂到
  `ALGORITHM.explain`；`steps` 每条一行，与 `calculate` 使用同一份上下文和派生路径。
  `display_name` 只用于用户展示；`name` 是配置与派生种子的稳定 ID，不得改名。

新增功能时新建子模块（例如 `render.py`、`storage.py`），并在本文件补充其职责一行；
不要把所有逻辑继续堆进 `__init__.py`。

## 包级约束

- Startup 必须零配置可用；缺少任何配置都要优雅降级而非崩溃。
- 配置统一走 `ScopedConfig`，dotenv 键保持 `LAVI__...`。
- 持久化路径只从 `__init__.py` 暴露的 `data_dir` 取得，不要自行拼 `Path(__file__).parent`。
- 子模块必须能在驱动初始化之前被 import；不要在模块级调用 `get_driver()` 的运行时属性。
- 面向外部的辅助子系统（网络请求、渲染、定时任务）按 best-effort 处理，失败记录日志即可。
- 新增用户可见配置时带合理的 Pydantic 校验边界，并保留合法的零值语义。
- 新增算法：新建 `decider_algorithms/<name>.py`，导出 `NAME`/`VERSION`/`WEIGHT`/
  `ALGORITHM`，并在 `decider_algorithms/__init__.py` 的 `ALGORITHMS` 中登记；不要使用
  import 时自动发现。算法行为变化时递增 `VERSION`，`name` 一经发布不得改名。
- 算法只能从 `DecisionContext` 派生随机性；禁止在算法或选择器内调用 `secrets`/全局
  `random`，以免每次决策出现第二份熵、破坏可复现性。

## 入口点约束（__init__.py）

- `require("nonebot_plugin_localstore")` 必须在 `import nonebot_plugin_localstore` 之前。
- `__plugin_meta__` 保持在最外层，`config=Config` 与 `supported_adapters` 与当前支持面一致
  （未绑定具体适配器时用 `None`）。
- 新增命令用 `on_command`/`on_message` 注册在 `__init__.py`，处理函数放子模块并以返回值或
  `finish()` 表达结果；不要在子模块里直接持有 `Matcher` 对象。`/lavi` 详细模式与
  `/lavireview` 都先发送 `summary`，再尝试把 `details` 发为合并转发；非 OneBot V11 或
  转发失败时退回普通消息。
