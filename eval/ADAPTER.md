# 接入一项新业务

先做一个可以穷举的小问题。从客户能观察的返回值或副作用向后推导需要的事实，避免把现有实现的每一个读取直接写成强制条件。否则下界只会重复原程序。

## 只评价规范与执行轨迹

在 `eval/` 运行。JSON 是语言无关接口，可以由 Go、Java 等程序导出。用 [示例规范](examples/fulfillment.json) 和 [执行记录](examples/fulfillment-traces.json) 测试。

```sh
python3 -m boundeval solve examples/fulfillment.json \
  --traces examples/fulfillment-traces.json --certificate /tmp/fulfillment-proof.json.gz
```

| 字段 | 含义 |
|---|---|
| `cost[q]` | 每次探测的正整数价格，操作编号从 0 开始 |
| `after[q]` | 此前必须已观察的列，用拓扑序编号 |
| `worlds[i].answers` | 世界 i 对所有探测的稳定回答，以整数编码 |
| `result` | 参照应返回的规范字符串，可编码异常、顺序和副作用 |
| `must` | 即使答案已知也必须完成的观察编号，例如已经消费的迭代器前缀 |
| `weight` | 正整数，控制平均成本的业务分布 |
| 每条实际轨迹 | 与世界一一对应，含 `trace` 操作编号数组和实际 `result`。重复读取按次计价 |

`solve` 给出模型内两种下界。只有有效轨迹才能作为实现上界。若两个世界所有观察都一致却需要不同结果，问题不可解。决策图默认最多 100,000 个状态，超预算报错，不把截断结果说成最优值。最坏状态数随操作数指数增长。用 `cube` 生成笛卡尔积前还要单独估计输入大小。

若只有成功路径的区分证据，可用 `python3 -m boundeval cover example.json`。输入示例为 `{"prices":{"a":2,"b":3,"both":6},"fixed":2,"rows":[["a","both"],["b","both"]]}`，必要成本为 7。查询的有效期已经编码在每一行中。该结果本身不提供可行实现。

## 从源码接入

1. 钉住 Git 提交和许可。在 [fixtures/commits.json](fixtures/commits.json) 增加 URL、版本、提交。使用 `git archive --format=tar.gz -o /path/to/eval/fixtures/NAME.tar.gz HEAD package tests LICENSE`。保留包导入所需文件、上游测试与实际许可证。归档必须带提交元数据。
2. 写 `cases/mycase.py`。可从 [graph](cases/graph.py) 或 [files](cases/files.py) 复制骨架。只将源码入口和物理观察放在适配器中，下界由引擎计算。
3. 先运行原版，人工检查观察点是否遗漏、参照是否独立。再提供破坏业务语义的负例。建议加入过早停止、漏报错误、失效缓存或多做写入等变异。
4. 执行 `python3 -m boundeval run mycase /新目录 --tlc`。只有计时与正确性都合格才导出 `review.patch`。默认可改动一个声明的现有生产模块，不能改测试或规范。若框架不识别源码形态，接入自己的 Agent 或用 `--patch` 交付完整差异。

### Python 模块约定

- `repo` 对应归档名，`source` 是相对包根目录的 Python 源文件，`target` 为限定函数名，`test` 是传给 pytest 的上游路径或节点。
- `spec()` 返回上表中的有限契约。业务规则要独立于候选实现。不要在模块顶层导入待测包。
- `prepare()` 在独立进程里构造观察器，返回 `run(answers) -> (result_string, list_of_probe_ids)`。每个世界重置全部状态。查询 ID 代表的是能看到的事实，按阶段区分可能过期的数据。
- `holdout(rng, count)` 生成额外样本，成功返回 None，失败返回可序列化反例。每种实现使用同一组种子。
- `workloads()` 返回 `{名称: 无参可重复调用函数}`。计时前组装输入，每次调用需要独立的可变状态。计时进程不安装计数探针。设置至少一个预期有收益的场景和一个对照场景。

### 接入 Coding Agent

```sh
python3 -m boundeval run graph /新目录 --rounds 4 --tlc --agent /absolute/path/to/adapter
```

`--agent` 必须放在最后。每轮在未改动源码的临时副本中启动该命令。stdin 收到 JSON，包含 `instruction`、`contract`、`report` 和 `previous` 补丁列表。stdout 只写相对原始版本的完整统一差异，或 `STOP`。不使用 Markdown 围栏。每轮都从干净快照重建。上轮若被拒，读取 `report.trials[-1].observed.counterexample` 或 `error`。前轮若保留，完整改动仍需包含上一轮想保留的部分。

```sh
# 用录制提案验证两轮反馈协议，无需外部模型
python3 -m boundeval run files /新目录 --agent python3 "$PWD/tests/replay_agent.py"
```

默认 `--goal probes` 要求平均或最坏读取成本至少一项下降，另一项不能变差。`--goal time` 允许两项持平。两者都对比原始负载计时，时间目标下多次通过时按最弱场景的配对耗时降幅选优。此排序用于筛选，不能据此断言两个候选间差异显著。原版已达到次数下界时，内置次数搜索直接停止；显式补丁仍可用于负例。

### 可信边界

框架用源码快照、进程隔离、散列与轨迹一致性检测意外偏差。它在本机执行候选、测试和适配器，不提供针对恶意程序的沙箱。只运行经审阅的可信代码。对第三方 Agent 做盲评时，应把评判器和隐藏样本放在独立环境，使用只读挂载与一次性隔离执行器。不能让 Agent 直接接触生产凭据或真实阵列。

本次接口支持静态 JSON 成本模型和 Python 源码执行。PowerFlex 适配器使用先前保存的 Go 证据。通用多语言源码插桩、自然语言规范自动形式化、无界并发及副作用的时序证明不在当前覆盖范围。
