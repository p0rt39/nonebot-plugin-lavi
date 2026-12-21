# 测试参考（描述性）

> 本文是测试布局与工具链的描述性参考。约束性条目归口于
> [../tests/AGENTS.md](../tests/AGENTS.md) 与根 [AGENTS.md](../AGENTS.md)。

## 工具链

项目使用 `uv`、`pytest`、`pytest-asyncio`、`nonebug`、`ruff`、BasedPyright、`prek` 与 `typos`。
`prek` 读取 `.pre-commit-config.yaml`；不要假设 `pre-commit` 可执行文件已安装。
BasedPyright 与 `prek` 不是声明的 dev 依赖，CI 对齐的类型检查命令用 `uvx` 自带工具本身。

常用命令：

```powershell
uv sync --all-groups
uv run ruff check .
uv run ruff format --check .
uvx basedpyright==1.40.0   # 先同步环境再跑；uvx 自带工具，但仍依赖 .venv 解析导入
uv run pytest
uv run poe test
prek run --all-files
```

`uv run poe test` 以 xdist（`-n auto`）跑 pytest 并产出 XML 覆盖率与 JUnit 报告。
现阶段未设置覆盖率门槛；功能落地后按实际覆盖情况在 `pyproject.toml` 的
`[tool.coverage.report]` 中加入 `fail_under`。

## 测试布局

- `conftest.py`：注册 OneBot V11 适配器，用 `nonebot.load_from_toml("pyproject.toml")` 加载插件。
- `fake.py`：构造 OneBot V11 群聊/私聊假事件，供 `nonebug` 的 `app.test_matcher` 使用。
- `test_command.py`：`handle_lavi()` 的参数分派与多候选决策——单字段算法名与未知名称
  静默回退、两字段候选与已知算法覆盖、3 个及以上字段的逻辑 A（含首字段未知按候选处理
  与首字段算法固定全部轮次）、`random` 前缀与默认是/否回退，命令参数对默认选择器的
  覆盖，以及自定义文案与肯定/否定词的渲染；记录 ID 行、详细回复末行与多候选逐轮标题/
  总算子数、逐轮不同算法时的摘要数量与记录 `round_algorithms`、单算法记录不写
  `round_algorithms`、`history_limit=0` 与写入失败提示、ID 冲突重签且不重算；
  `handle_review()` 的 UUIDv4 格式校验、停止历史、记录缺失、损坏文件、大小写等价、
  原记录/复算/核对状态、多候选复查与翻转 `winner_index`、多算法逐轮重放与版本缺失、
  版本缺失展示全部候选、复算异常、旧格式记录兼容、历史文案变更后的候选还原与滚动淘汰。
- `test_config.py`：`TextConfig` 的嵌套构造、`LAVI__TEXT__...` 环境变量解析、必填占位符、
  非法占位符/花括号、空白纯文本字段、允许空步骤标题，以及 `LAVI__HISTORY_LIMIT` 的
  默认值、环境变量解析与负数拒绝。
- `test_decision.py`：多候选决策核心契约——`parse_invocation()` 的全部分支（空、单字段
  已知/未知、两字段、3+ 字段、自定义默认候选、空白与重复项）、逻辑 A 各分支的缩减路径、
  调用次数、轮次标题与最终胜方原序索引、派生上下文与算子累计（排除选择器与派生开销）、
  逐轮调用选择器并允许不同算法、`random` 选择器逐轮复算确定性、`Decision.round_algorithms`
  与 `decider_label`、同上下文确定性复算、`trace` 只调用 `explain` 且不重复调用
  `calculate`、`trace=False` 不产生步骤、`Decision` 字段校验、
  `capture_context()` 的时间/进程/熵采样、异常传播。
- `test_decider_algorithms.py`：注册表唯一性、算法确定性、算法确实使用上下文熵；
  地占盾盘的参考盘、转置/异或不变量与裁判偶数性；Obi 字母、Ifa 奥杜奇偶与
  Eyeife 转 Ifa、第二次 Obi 确认、Ifa 确认与重开分支；`trial` 的位域拆分、
  逐位多数主算子、内积奇偶、13 票阈值与算法/选择器 purpose 域分离；每个算法的
  `explain()` 与 `calculate()` 答案一致且给出非空、按算法结构组织的步骤；内置算法的
  显示名与回退规则。
- `test_selector.py`：固定/随机选择、零权重禁用、`omega` 位映射与 `lambda % N` 规则、
  `available_algorithms()` 的过滤与排序、未知/重名算法拒绝、种子域分离。
- `test_render.py`：简洁模式的仪式名、结果行、详细模式的空行分隔、算子数量与演算步骤，
  复查的原记录块、可选复算块、核对状态、任意长度候选列表与动态值折叠、多算法记录
  的原算法列表与 `N 种算法` 首行、旧格式记录按 `affirmative_wins` 显示第 1/2 项，以及
  `TextConfig` 自定义模板、空步骤标题与转义花括号；不依赖字体宽度或边框。
- `test_storage.py`：记录字段与 JSON 形状往返、多选项 `winner_index` 往返与非法值拒绝、
  `round_algorithms` 序列往返/非法序列拒绝/单算法与旧记录不写出该字段、旧版无
  `winner_index` 记录的读取与重写形状保持、UTC 微秒与 64 位整数精度、滚动窗口与调小
  上限后的只读窗口、ID 冲突、损坏/空/未知版本/重复 ID 文件保留、`limit=0` 暂停、多
  store 并发追加、`os.replace` 失败后的原件与临时文件清理，以及 context 完整性校验。
- `plugin_test.py`：插件加载与元数据冒烟测试、`/lavi` 的 nonebug 命令交互测试
  （单字段算法覆盖、三字段首字段未知按逻辑 A 处理、两候选与多候选详细模式逐轮标题、
  `random` 逐轮不同算法的摘要数量与详细步骤、自定义文案/肯定词与异常降级文案），以及
  固定采样下的决策 → 重启 store → 另一用户跨群复查（含多候选记录往返）、历史文件字节
  不变与同一采样重复决策签发不同 ID。

`test_decision.py` 直接调用 `decision.py`/`protocol.py`，不经过 NoneBot matcher。
`test_command.py` 直接 `await command.handle_lavi()` / `command.handle_review()`，为每个
测试构造 `tmp_path` 下的 `HistoryStore`，并用固定的 `command.uuid4` 控制记录 ID。
命令级测试通过 monkeypatch 替换插件入口的 `algorithm_selector`、`plugin.history_store`、
`command.capture_context` 或 `command.uuid4`，使回复可精确断言，同时保留真实的命令解析、
持久化与 `finish()` 路径。复查测试把 `capture_context`、默认选择器与 `uuid4` 替换为
直接失败的函数，以证明复查不重新采样、不重选算法、不签发新 ID。

新增功能时按 `<subsystem>` 新建 `test_<subsystem>.py`，命令级交互测试留在 `plugin_test.py`。
算法测试使用固定 `DecisionContext` 做确定性断言，不写依赖概率分布的统计测试。

## 隔离约定

`tests/conftest.py` 在 NoneBot 初始化前把 `LOCALSTORE_PLUGIN_DATA_DIR` 指向一次性临时目录，
使套件永远不读写仓库 `data/` 树。`.env.test` 中的 `LOCALSTORE_USE_CWD=true` 会让 localstore
回退到仓库目录，因此隔离的根因是前置的临时目录设置，不是 `.env` 的加载顺序。

从 `nonebot_plugin_lavi` 的 import 放在测试函数内部，避免在 NoneBot 初始化前 import 插件。
