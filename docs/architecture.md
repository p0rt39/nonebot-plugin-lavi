# LaVI 架构参考（描述性）

> 本文是**描述性参考**，不是权威指令。约束性条目见各级 [AGENTS.md](../AGENTS.md)。
> 源码与测试始终是最终事实来源。

## 项目形态

```text
src/nonebot_plugin_lavi/
├── __init__.py              # NoneBot 集成：__plugin_meta__、配置、data_dir、matcher 注册
├── config.py                # Config / ScopedConfig / TextConfig（dotenv 前缀 LAVI__）
├── protocol.py              # 决策上下文、Algorithm/Explanation/Decision、DecisionRecord、算子计量与位派生
├── decision.py              # 参数解析、逻辑 A 多轮编排与派生上下文（产出 Decision，无 NoneBot 依赖）
├── selector.py              # 算法注册表校验与选择策略
├── command.py               # /lavi 与 /lavireview 处理函数（不持有 Matcher）
├── storage.py               # DecisionRecord 的原子滚动持久化
├── render.py                # 决策答案、详情块与复查文本渲染
├── forward.py               # OneBot V11 合并转发工具
└── decider_algorithms/
    ├── __init__.py          # 显式算法注册表
    ├── dayan.py             # 大衍筮法算法
    ├── geomancy.py          # 地占盾盘算法
    ├── obi_ifa.py           # Obi / Ifa 宝螺算法
    └── trial.py             # 十三算子合议算法
tests/
├── conftest.py              # NoneBot 初始化、适配器注册、数据目录隔离
├── fake.py                  # OneBot V11 假事件构造
├── test_command.py          # 命令参数解析、多候选逻辑 A 与复查
├── test_config.py           # 文案配置默认值与校验
├── test_decision.py         # 多候选决策核心契约
├── test_decider_algorithms.py
├── test_render.py           # 回答、详情块与复查渲染
├── test_forward.py          # 合并转发节点与 API 分派
├── test_selector.py
├── test_storage.py          # 滚动存储、文件锁、原子替换与损坏恢复
└── plugin_test.py           # 插件加载、命令交互与跨会话复查

当前状态：多候选参数解析与逻辑 A、决策核心、算法选择、`/lavi` 命令、滚动历史与
`/lavireview` 复查均已接通；旧版两候选记录保持可读、可复查。历史与持久化契约见下文
“决策记录与复查”和“持久化”。

## 运行时入口

`__init__.py` 是唯一与 NoneBot 生命周期耦合的文件：

- 定义 `__plugin_meta__`（`type="application"`，`config=Config`，`supported_adapters=None`）。
- `require("nonebot_plugin_localstore")` 后用 `store.get_plugin_data_dir()` 取得 `data_dir`。
- 读取 `get_plugin_config(Config).lavi` 得到 `plugin_config`；其中 `plugin_config.text`
  是 `TextConfig` 文案模板，随命令一起传给 `handle_lavi()` / `handle_review()`。
- 用 `data_dir` 与 `plugin_config.history_limit` 构造一次 `HistoryStore`，供两个命令共用；
  构造只保存路径与容量，首次读写在 worker 线程中按需访问 `history.json`。
- 用 `build_selector()` 构建一次算法选择器；配置的算法名无效时记录 WARNING 并回退到
  `random`，保证插件仍可加载。命令层在首字段是已知算法名（含 `random`）时按参数临时构建
  选择器，覆盖该默认值。
- 注册 `/lavi` 与 `/lavireview` matcher，并调用 `command.handle_lavi()` /
  `command.handle_review()`；处理函数不持有 `Matcher`。`handle_lavi()` 返回
  `DecisionReply(summary, details)`：`handle_review()` 也返回同一结构。入口先发送只含
  必要内容的 `summary`；`details` 存在时仅在 OneBot V11 目标上通过 `forward.py` 发为
  合并转发，其他适配器或发送失败时退回第二条普通消息。处理函数抛异常时，入口记录日志
  并回复 `LAVI__TEXT__UNAVAILABLE` 配置的降级文案。

新增命令与生命周期钩子也注册在这里，处理逻辑放同级子模块，避免把业务继续堆进入口文件。

## 多候选决策骨架

`protocol.py` 与 `decision.py` 构成不依赖 NoneBot 的决策核心；命令层通过
`command.handle_lavi()` 接入。

```text
arguments ──parse_invocation──> (algorithm?, options)
                                   │
              algorithm? ──build_selector(name)──> per-command selector
                                   │
capture_context() ──> DecisionContext
                                   │
                          logic A rounds: selector(call_context) ──> Algorithm
                              round i context: original (i=1) or derived (i>=2)
                              Algorithm.calculate(ctx) ──> bool
                              Algorithm.explain(ctx) ──> Explanation
                                   │
                             result: Decision(options, winner_index, round_algorithms,
                                              primary algorithm/version/display_name,
                                              operator_count, steps)
                                        │
        render_answer + render_details / review summary + review details
                                        │
                         DecisionReply(summary, details)
                                        │
                     summary first; details as merged forward
```

- `parse_invocation(arguments, *, default_options=DEFAULT_OPTIONS)` 只按空白切分字段
  （引号不解析、重复项不去重、大小写与标点保留）并返回
  `ParsedInvocation(algorithm, options)`：
  - 空参数返回 `(None, default_options)`；默认 `default_options` 为 `("是", "否")`，命令层
    传入 `TextConfig.affirmative` / `TextConfig.negative`。
  - 首字段是可选算法名（`selectable_algorithm_names()` 含启用算法与 `random`）时，
    剩余字段不超过 1 个则使用 `default_options`（覆盖 1 字段算法名与 2 字段“算法名 +
    第二字段作为单参数处理”，第二字段即使也是算法名也不覆盖首字段算法）；剩余字段
    不少于 2 个时全部作为候选。
  - 首字段不是已知算法名且只有 1 个字段时返回 `(None, default_options)`（未知名称
    静默回退配置算法）；其余 2 个及以上字段全部作为候选——2 个字段即两个候选，
    3 个及以上字段进入逻辑 A。未知算法不再产生错误提示或中止命令。
- `capture_context()` 只采样一次 UTC 时间、进程 `pid` 与三个独立的 64 位 `nonce`，
  封装为 `DecisionContext`。每次裁决调用都会以该轮的上下文调用一次 `selector`：固定
  选择器始终返回同一算法，`random` 选择器则为每一轮独立随机选择算法。选择器与算法
  看不到命令原文，也不能各自重新采样。选择器与算法分开计数：每次选择器派生、以及
  派生子上下文的种子派生都在 `count_operators()` 之外，不计入 `operator_count`。
- 多轮随机性与上下文：第 1 次裁决调用直接使用原始 `context`（两候选路径与旧版逐位
  一致），选择器也接收该原始上下文；第 `i >= 2` 次调用使用由原始上下文确定性派生的
  子上下文（选择器与算法都接收该轮的 `call_context`）：
  ```python
  DecisionContext(
      timestamp=context.timestamp,
      pid=context.pid,
      nonce1=derive_seed(context, purpose=f"decision:call:{i}:nonce1"),
      nonce2=derive_seed(context, purpose=f"decision:call:{i}:nonce2"),
      nonce3=derive_seed(context, purpose=f"decision:call:{i}:nonce3"),
  )
  ```
  派生在 `count_operators()` 之外执行，不计入算子数；每次算法调用各自进入一次
  `with count_operators()`，`Decision.operator_count` 是各次调用计数之和，不含选择器与
  派生子上下文的开销。每轮实际使用的算法记录为
  `AlgorithmUse(name, version, display_name)`，`Decision.round_algorithms` 保存逐轮
  序列；固定算法多轮时序列元素相同，`random` 多轮时可能出现不同算法。
- 逻辑 A 用 `(original_index, text)` 条目追踪候选，布尔约定：`True` = 选择前半组 /
  归入前半组 / 最终选第一项，`False` = 后半组 / 最终选第二项。`len(options) >= 3` 时循环
  直到恰剩 2 项：
  - 任意轮次 `len(active) == 3`：使用重叠分组 `active[:2]`（前 2 项）与 `active[1:]`
    （后 2 项），中心项同时属于两组；调用一次裁决选组，再进入最终二选一。
  - 奇数 `n >= 5`：`k = n // 2`，`front = active[:k]`、`center = active[k]`、
    `back = active[k+1:]`；第一次裁决决定 `center` 归入前半组（`True`，
    `first_group = (*front, center)`、`second_group = back`）还是后半组（`False`，
    `first_group = front`、`second_group = (center, *back)`）；第二次裁决在
    `first_group`（`True`）与 `second_group`（`False`）中选择进入下一轮的组。
  - 偶数 `n >= 4`：`k = n // 2`，`first_group = active[:k]`、
    `second_group = active[k:]`；调用一次裁决选组。
  - 各分支严格缩减且至少保留 2 项；循环结束后再调用一次裁决在两项中二选一，最终
    `winner_index` 为中标条目的原始索引，重复文本候选也能区分第几项。
- 详细模式（`trace=True`）：`len(options) == 2` 时 `steps` 就是唯一一次算法调用的
  `steps`，不加轮次标题；`len(options) >= 3` 时每次裁决调用先追加一行轮次标题，再追加
  该次算法的 `steps`（无 `explain` 的算法只有标题）。标题按调用序从 1 编号，固定格式：
  - 中心归属：`第 {i} 次裁决：中间项「{center}」归入{前半组|后半组}`
  - 分组选择（3 项重叠组与偶数/奇数选组）：
    `第 {i} 次裁决：前半组「{前半组文本}」 vs 后半组「{后半组文本}」→ {前半组|后半组}`，
    组内文本用 ` / ` 连接
  - 最终二选一：`第 {i} 次裁决：「{a}」 vs 「{b}」→ 「{winner}」`

  仅在 `trace=True` 时构造标题字符串；`trace=False` 时 `Decision.steps == ()`。
- 普通模式调用 `calculate()`；详细模式在算法提供 `explain()` 时只调用一次 `explain()`，
  从同一次演算中取得答案与步骤，避免重复派生。`Explanation(answer, steps)` 的 `steps`
  每条一行，只使用传入的 `DecisionContext` 派生值构造。`selector` / `calculate` /
  `explain` 抛出的异常原样向上传播。
- `Decision` 字段为 `options: tuple[str, ...]`、`winner_index: int`、`algorithm`、
  `algorithm_version`、`display_name`、`operator_count`、`steps: tuple[str, ...] = ()`
  与 `round_algorithms: tuple[AlgorithmUse, ...] = ()`；标量
  `algorithm`/`algorithm_version`/`display_name` 描述首轮算法，`__post_init__` 校验
  `len(options) >= 2`、`0 <= winner_index < len(options)` 及首轮字段与
  `round_algorithms[0]` 一致。`answer` 属性返回 `options[winner_index]`。
  `display_name` 来自 `Algorithm.label`：优先使用 `Algorithm.display_name`，未设置时
  回退到稳定的 `name`；`Decision.algorithm` 始终保留稳定 ID。`used_algorithms` 按首次
  使用顺序去重，`decider_label` 在只使用一种算法时返回该算法显示名，使用两种及以上
  不同算法时返回 `N 种算法`（简洁回复不罗列算法名）。
- 命令层用 `render.render_answer()` 生成首行与结果行，传入 `decision.decider_label`
  （单算法显示算法名，多算法显示 `N 种算法`）；`detailed`
  开启时另用 `render.render_details()` 生成算子数行与步骤，作为 OneBot V11 合并转发的
  节点内容，不再拼进首条回复；其他适配器按第二条普通消息发送。这些行的模板来自
  `TextConfig`（`LAVI__TEXT__...`），必填占位符分别是 `{decider}`、`{answer}`、
  `{operator_count}` 与各记录字段占位符；动态值先折叠为单行再代入。`steps_header` 为
  空字符串时不输出步骤标题。首条回复与详情块都只用纯文本换行与常见标点/emoji，不做
  边框、对齐或字体宽度计算，避免不同适配器的渲染差异。渲染只影响展示，不改变
  `decision.decide()` 返回的答案与元数据，也不参与随机性。

## 决策记录与复查

`command.handle_lavi()` 在 `decide()` 成功后才签发 `uuid4()` 记录 ID，并把这一次
`capture_context()` 的完整采样与决策元数据组装成 `DecisionRecord`。记录保留
`record_id`、`context`（timestamp/pid/三个 nonce）、`options`（全部原候选）、
`algorithm`、`algorithm_version`、`display_name`、`affirmative_wins`、
`operator_count` 与 `winner_index`；事件身份、聊天原文与可再生的 `steps` 一律不写入。
新记录同时填写 `winner_index` 与 `affirmative_wins = (winner_index == 0)`。全程使用
两种及以上不同算法时另写 `round_algorithms`（逐轮 `AlgorithmUse` 序列）；只使用一种
算法时该字段为 `None`，因序列化使用 `exclude_none=True` 而不会出现在 JSON 中，标量
`algorithm`/`algorithm_version`/`display_name` 始终描述首轮算法。

`DecisionRecord` 的校验与兼容规则：

- `options` 为 `tuple[str, ...]` 且长度必须 `>= 2`。
- `context` 必须五个键齐全且 timestamp 带 UTC 零偏移。
- `winner_index` 为可选字段：缺省（`None`）时仅允许 `len(options) == 2`；非空时要求
  `0 <= winner_index < len(options)` 且 `affirmative_wins == (winner_index == 0)`。
- `round_algorithms` 为可选字段：缺省（`None`）时使用标量单算法语义；非空时要求至少
  2 轮、至少包含 2 种不同 `(name, version)` 算法，且首项与标量
  `algorithm`/`algorithm_version`/`display_name` 一致。
- 只读属性 `winning_index`：`winner_index` 非空时返回它，否则按旧记录语义返回
  `0 if affirmative_wins else 1`。`used_algorithms` 在 `round_algorithms` 非空时按首次
  使用顺序去重，否则返回由标量字段构造的单元素元组。旧版两候选记录没有 `winner_index`
  或 `round_algorithms` 字段也能读取与复查。

- 保存成功后才回复；简洁与详细模式的首条回复都由结果行、`TextConfig.record_id` 与必要
  提示组成。写入失败或 `history_limit=0` 时仍保留答案与 ID，并分别附加“记录未保存”/
  “历史记录已关闭”提示；存储错误与算法不可用分开处理，前者不触发
  `LAVI__TEXT__UNAVAILABLE`。
- `HistoryStore.append()` 遇到 ID 冲突抛 `DuplicateRecordId`，命令层只重新签发 ID 并重试
  保存，不重新演算。其他读写错误统一为 `HistoryUnavailable`。
- `/lavireview <记录ID>` 只接受标准 36 字符、带连字符的 UUIDv4（大小写等价），按 ID
  直接查询，不按用户/群/适配器过滤，也不提供列表。历史关闭、记录缺失、文件不可读分别
  使用独立文案。
- 复查由 `decider_algorithms.ALGORITHMS` 按 `(algorithm, algorithm_version)` 精确定位
  实现；权重只影响新决策。单算法记录（`round_algorithms is None`）用固定选择器重放；
  多算法记录按 `round_algorithms` 逐轮定位实现，并构造按顺序返回记录算法的选择器，复算
  调用 `decide(record.options, context=record.context, selector=..., trace=True)`，用历史
  全部候选与同一原始上下文按相同的派生子上下文规则重放所有轮次；`trace=True` 让有
  `explain()` 的算法调用一次 `explain()`，没有 `explain()` 的算法由 `calculate()` 计算。
  任一记录的算法版本缺失时返回版本不可用；记录序列中的算法超过可用版本或复算抛错时
  返回复算失败。
- 核对条件为 `replay.winner_index == record.winning_index` 且
  `replay.operator_count == record.operator_count`（多算法记录还核对逐轮
  `(name, version)` 序列完全一致），同时满足为 `复查一致。`，否则为 `复查不一致。`；
  版本缺失或复算抛错时省略详情块中的复算部分，分别显示版本不可用/复算失败。
- `render_review_summary()` 生成首条复查回复：记录 ID、按 `winning_index` 定位的第 N 项
  原结果与核对状态。`render_review_details()` 生成详情块：UTC ISO 时间、原算法（单算法
  为 `显示名（name vN）`，多算法按首次使用顺序列出各算法）、按原序列出的全部候选
  （任意长度）、原算子数，存在复算时追加 `render_detailed()` 块（`decider_label` 为多
  算法时显示 `N 种算法`）。详情块仅在 OneBot V11 下作为合并转发发送，其他适配器按
  第二条普通消息发送。

## 内置算法

四个算法都不创建 `random.Random`，而是让 `DecisionContext` 直接参与位级运算：
`protocol.derive_algorithm_bits()` 为每个采样点派生一个 64 位 BLAKE2b 算子并取最高位；
`trial` 则通过 `derive_algorithm_operators()` 使用完整的 64 位算子。

- `dayan`：五十根蓍草取一根不用，余四十九根；每爻三变，第一变以 3:1 移除五根或
  九根，后两变各以 1:1 移除四根或八根，三变后余数除以四得到 6/7/8/9。爻值概率为
  1/16、5/16、7/16、3/16，因此变爻、之卦和阳爻多数都不适合直接映射为二元结果；
  但阴阳极性（6/8 对 7/9）恰为 8/16 对 8/16。算法取本卦六爻阳爻数量的奇偶，
  64 种本卦中正好 32 种回答“是”，无需多轮重抽或额外去偏。
- `geomancy`：16 个爻位组成四母图（每图四行，1 表示单点/主动，0 表示双点/被动）；
  四女由四母转置得到，四侄、左右见证与裁判按逐行异或得到。裁判必为偶数图；按传统
  简易是非读法，稳定图回答“是”，流动图回答“否”。`FIGURES` 表同时记录 16 图的传统
  稳定/流动属性。
- `obi-ifa`：每轮四枚宝螺给出 Obi 字母（分布 1:4:6:4:1）。首轮 Eyeife 直接转 Ifa；
  首轮非 Eyeife 时再掷一次 Obi：第二次 Eyeife 则按首轮结果，否则转 Ifa；Ifa 为真按
  首轮结果，Ifa 为假重开一轮。Ifa 由八枚宝螺组成奥杜，以单爻数量奇偶判定。重开时
  每个阶段使用带轮次的 purpose，因此每轮都得到新的采样位；该协议最终先验仍为 50/50。
- `trial`：派生 13 个 64 位算子，每个算子的高 32 位作为主算子份额、低 32 位作为选票。
  13 个高半按位多数得到 32 位主算子（全零时取 1）；主算子与每张低半选票做内积奇偶，
  得到 13 票，7 票及以上回答“是”。主算子只依赖高半、选票只依赖低半，两个位域不相交；
  固定主算子后 13 票独立且各半，奇数票多数在组合上恰为 1/2。

四个内置算法都提供 `explain()`：`dayan` 列出六爻的移除数、余数与阴阳；`geomancy`
列出四母/四女/四侄/见证/裁判；`obi-ifa` 列出每轮 Obi、Ifa 奥杜与确认/重开分支；
`trial` 列出主算子、13 张选票与肯定票数。四个算法分别设置显示名「大衍」「地占」
「宝螺」「裁判」。

## 算法选择与注册

- `decider_algorithms/` 每个文件实现一个算法，导出 `ALGORITHM`；`__init__.py` 是显式
  注册表，不使用自动发现。新增算法需要同时改文件与注册表，保证打包与 review 可控。
- `Algorithm` 元数据包含稳定的 `name`、整数 `version`、整数 `weight`、纯函数
  `calculate`、可选 `display_name` 与可选 `explain`。行为变化时递增 `version`，使派生
  种子随契约变化。`display_name` 只用于展示，`label` 在未设置时回退到 `name`。当前
  `weight` 只作为启用标记：`0` 表示禁用，正值不参与概率分配。
- `LAVI__ALGORITHM` 默认 `random`：`selector.py` 从 `DecisionContext` 派生 13 个
  64 位算子；取第 `i` 个算子的第 `i` 位（MSB 起）填入 26 位 `omega` 的前半，取第
  `14 - i` 个算子的倒数第 `i` 位填入后半；对 `omega` 做 BLAKE2b 哈希得到 `lambda`，
  再以 `lambda % N` 选择算法。也可填具体 `name` 固定算法。配置无效时入口记录 WARNING
  并回退到 `random`。
- `/lavi` 在 `parse_invocation()` 返回非空算法名（首字段是启用算法或 `random`）时把
  该名称交给 `build_selector(name=...)`，为本次决策覆盖配置选择器；否则沿用配置选择器。
  1 字段未知名称已在解析阶段回退为 `None`，不会触发未知算法错误。`available_algorithms()`
  负责注册表校验、过滤零权重并按 `name` 排序，供 `selectable_algorithm_names()` 和
  `build_selector()` 使用。
- 算法必须同步、纯函数化，只读 `DecisionContext`；不得访问 NoneBot、网络、文件或全局
  `random`。需要外部资源的算法应在启动阶段预取，而不是在 `calculate` 里阻塞。
- `tests/test_decider_algorithms.py` 验证注册表、算法确定性与上下文熵，并用固定样本
  检查地占盾盘的转置/异或结构、裁判必为偶数图、大衍筮法的变数分布与阳爻奇偶、
  Obi 字母/Ifa 奥杜奇偶与 Eyeife 转 Ifa 分支，以及 `trial` 的位域拆分、逐位多数、
  内积奇偶与 13 票阈值；`tests/test_selector.py` 用假算法验证固定/随机/禁用/重名规则、
  `omega` 位映射与 `lambda % N` 选择，避免统计型断言；`tests/test_decision.py` 验证
  `parse_invocation()` 全部分支、逻辑 A 各分支的轮次/标题/胜方索引、逐轮选择器与混合
  算法、派生上下文与算子累计、`Decision` 校验与异常传播；`tests/test_command.py` 验证
  命令层的参数分派、算法覆盖、多候选逻辑 A、逐轮混合算法摘要与复查（含旧记录兼容）。

## 新增功能时的落点

| 需要的能力 | 放到哪里 |
|---|---|
| 新的用户配置 | `config.py` 的 `ScopedConfig`，同步 README 配置表 |
| 跨子模块的数据结构 | `protocol.py` |
| 业务流程 / 外部调用 | 新建同级子模块，并在包级 `AGENTS.md` 记录职责 |
| 新的决策算法 | `decider_algorithms/<name>.py`，并在该包 `__init__.py` 注册 |
| 命令与事件注册 | `__init__.py`，处理函数在子模块 |
| 持久化文件读写 | 以 `data_dir` 为根，原子替换写入 |

## 持久化

插件数据目录来自 `nonebot-plugin-localstore`（`.env` 中可由 `LOCALSTORE_PLUGIN_DATA_DIR`
覆盖）。读写规则：

- 路径只从入口暴露的 `data_dir` 派生，不用 `Path(__file__).parent` 或 `os.getcwd()`。
- 文件写入使用同目录临时文件，`flush`、`os.fsync()` 后以 `os.replace()` 原子替换，避免
  留下半截 JSON；失败只清理本次临时文件。
- 时间戳使用时区感知的 UTC datetime。
- JSON 形状一旦发布即视为对外契约，字段变更需保持向后兼容或提供迁移路径。

决策历史文件为 `data_dir/history.json`，形状固定为
`{"schema_version": 1, "records": [...]}`，`records` 从旧到新排列，保留最近
`LAVI__HISTORY_LIMIT` 条（全部会话共享）。序列化时使用 `exclude_none=True`，使旧版
两候选记录重写后不会多出 `"winner_index": null`，新记录则写出非空 `winner_index`。
同一目录的所有读写都在 `history.json.lock` 的跨进程文件锁内完成，阻塞部分整体放入
`asyncio.to_thread()`；每次取得锁后重新加载最新快照，因此多个进程同时追加不会丢记录。
读取只查看末尾 `limit` 条且不重写文件；追加成功时才把磁盘内容裁剪到新窗口。

缺少文件视为空历史。空文件、损坏 JSON、未知 `schema_version`、记录校验失败、文件内
重复 ID、锁超时与文件系统错误统一抛 `HistoryUnavailable` 并保留原件，绝不把损坏文件
当空库覆盖。`limit=0` 时存储层拒绝追加并让查询返回空，命令层提前短路，避免 `[-0:]`
被当作无限窗口。

## 待定

适配器支持面已明确：插件本身支持所有适配器，合并转发增强仅在 OneBot V11 下可用，其他
适配器退回普通消息。后续持久化字段扩展在功能设计确定后补充到本文与各级 `AGENTS.md`；
`protocol.py`/`decision.py`/`selector.py`/`storage.py` 的公开契约以源码与对应测试为准。
