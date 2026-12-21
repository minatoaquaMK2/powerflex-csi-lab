# BoundEval · 用可执行契约评价 Coding Agent

[交互实验台](https://minatoaquamk2.github.io/powerflex-csi-lab/eval.html) · [求解器](boundeval/model.py) · [独立复核](boundeval/audit.py) · [TLA+](formal/Bellman.tla) · [接入新仓库](ADAPTER.md) · [PowerFlex 方法论](../METHODOLOGY.md)

**一个 Agent 能删掉多少工作，取决于业务允许它不知道什么。** 给出有限的业务规范、可观测操作及真实源码入口，BoundEval 可以自动计算必要查询成本，执行原版和补丁以寻找可行上界，用反例拒绝改变行为的方案，最后独立测量耗时。

仍然由人或了解业务的 Agent 定义可检查的规范、故障与代价，并写源码观测适配器。引擎不从自然语言或任意源码猜出全部业务语义。它针对有限、可枚举、带正成本的确定性查询模型。它可以求出这个模型的精确最优值，不能证明任意程序的渐近复杂度或生产正确性。

## 一分钟复查

在仓库根目录进入 `eval/`，使用 Python 3.12+ 标准库和 Git。不要使用 `-O`。

```sh
cd eval
python3 check.py
python3 -m boundeval solve examples/fulfillment.json --traces examples/fulfillment-traces.json
python3 -m boundeval powerflex
```

第一条复查证书、原版和候选轨迹、补丁散列、历史 TLC 结果、计时方向和网页数据。第二条是四个世界的发货判定，第三条用通用最小覆盖求解器重算既有 PowerFlex 的 3 组契约 × 2 个协议，并与留存的 Go HTTP 轨迹交叉核对。没有重新运行 PowerFlex 虚拟机。

## 跨仓库实测

每个任务的计费操作不同。表中的 L 表示该目标下的必要成本，U 来自通过契约检查的真实实现。“平均”按该行所有允许输入等权计算。“最坏”单独最小化。时间是另一个目标。

| 仓库与目标 | 有限输入 | 平均原版 → 选中 U | 最小平均 L | 最坏原版 → 选中 U / L | 裁决 |
|---|---:|---:|---:|---:|---|
| [NetworkX 3.5](results/graph/report.json) · 邻接表查询 | 256 | 4 → 2.421875 | 2.421875 | 4 → 4 / 4 | [逐步移除已覆盖节点](results/graph/review.patch) |
| [Boltons 25.0.0](results/files/report.json) · 稳定类型探测 | 729 | 3.255144 → 2.736626 | 2.736626 | 12 → 6 / 6 | [第二轮通过](results/files/review.patch) |
| [Boltons 动态探测](results/volatile/report.json) | 729 | 2.658436 → 2.658436 | 2.658436 | 6 → 6 / 6 | 上一行补丁被拒，保留原版 |
| [more-itertools 10.7.0](results/stream/report.json) · 迭代器消费次数 | 256 | 6.90625 → 6.90625 | 6.90625 | 8 → 8 / 8 | 已最优，停止搜索 |
| [more-itertools 耗时](results/stream_time/report.json) | 同上 | 6.90625 → 6.90625 | 6.90625 | 8 → 8 / 8 | [保留消费顺序，降低耗时](results/stream_time/review.patch) |

三份候选的计时来自 macOS arm64、CPython 3.14.6。每种负载分别为两进程预热，按 AB/BA 顺序交替 24 对区组，用 `1 − 新耗时 / 原耗时` 逐对取中位数，5,000 次配对重采样。不把不同工作负载混成总分。每个数字均为单函数的测量值。

| 负载 | 原版 → 候选，每次 ns | 耗时降幅 | 95% 自举区间 |
|---|---:|---:|---:|
| [NetworkX 稠密](results/graph/r1/clock.json) | 76,273 → 7,340 | **90.41%** | 90.34% 至 90.54% |
| NetworkX 稀疏 | 23,337 → 22,591 | 3.37% | 2.88% 至 4.02% |
| [Boltons 二进制](results/files/r2/clock.json) | 28,825 → 18,785 | **34.88%** | 34.50% 至 36.00% |
| Boltons 文本 | 18,528 → 18,681 | −0.64% | −1.60% 至 0.48% |
| [more-itertools 完整扫描](results/stream_time/r1/clock.json) | 803 → 444 | **45.07%** | 43.34% 至 47.22% |
| more-itertools 提前结束 | 303 → 203 | 33.45% | 32.11% 至 34.11% |

### 三件不同的事

1. **少读。** [NetworkX](cases/graph.py) 对 4 个站点和 2 个客户的所有有向覆盖组合枚举。一次 `G[u]` 读取整行，服务节点自身已覆盖。密集计时用 96 个站点各连到全部 96 个客户，稀疏计时则各连一个客户。一个站点足够时立刻返回。最坏查询次数没变。结论依赖图稳定、行读取无副作用，其他未计价访问途径不在模型中。
2. **不能省错。** [Boltons](cases/files.py) 的 6 个文件有二进制、文本、抛错三种探测结果。第一轮用惰性求值，输入 `[0,0,0,0,1,2]` 的最后一个 I/O 错误被提前返回的“混合类型”吞掉。第二轮先完整探测一次再复用，保留首个异常。[动态契约](cases/volatile.py) 改为 3 个文件 × 两个独立时点，比较构造结果与原有行为。完全相同的补丁在 `[0,0,0,0,0,1]` 上失败。另有 [单文件实测](results/boundary.json)。**不能把稳定文件的补丁当作通用替换。** 计时只用 128 个 BytesIO 或 StringIO。
3. **换成本项。** [more-itertools](cases/stream.py) 对 8 个布尔值判断恰好 3 个为真。第 4 个真值出现时停止，否则消费到末尾。将迭代器位置作为可观察行为后，原版已经做到最少消费。切到耗时目标后，Codex 提出使用 `islice` 跳到第 n 个真值，再取一个，异常参数回退原实现。计时用 128 个元素，分别找 43 个及 1 个匹配项。

上游仅运行目标测试文件，NetworkX 20 项、Boltons 82 项、more-itertools 535 项。每个通过枚举的版本再跑 1,500 个固定种子扩展样本。`holdout` 表示不参与有限表求解的额外分布，种子公开，不是防作弊的隐藏测试。计时和枚举用不同规模，不能把枚举的精确最优性外推到所有规模。

## 怎样自动求上下界

### 固定成功路径

沿用 [PowerFlex 研究](../powerflex-go/METHODS.md)，每行列出一对历史在决策前可用的区分查询。最便宜的命中集加上固定写入是必要条件。仍然需要可执行见证证明能够达到。[覆盖求解器](boundeval/cover.py) 支持带权查询，最多 20 个有效列。时间窗口由契约编译者预先限定。

### 未知答案会改变下一步

令 B 为仍然可能的输入世界，K 为已读取的列。若所有剩余世界要求同一结果且必须发生的观察均已完成，就可以安全停止。否则，合法的下一次查询 q 按答案 a 将 B 划分为子集。查询结果在本次任务内稳定，正成本查询无需重复。不同时间的观察必须建成不同列。

记 w(B) 为权重和。引擎同时求两套策略，分别最小化加权总成本 T 与最坏成本 M。

$$
T(B,K)=\min_{q}\left[w(B)c_q+\sum_a T(B_{q,a},K\cup\{q\})\right]
$$

$$
M(B,K)=\min_{q}\left[c_q+\max_a M(B_{q,a},K\cup\{q\})\right]
$$

停止节点取零。根节点 T 除以总权重就是最小平均成本。任何正确的确定性策略都得选一个合法的第一步，其每个分支都不能比子问题最优值更好。反过来，按每个节点的获胜边行动，便构造了取等的抽象决策树。对剩余列数做归纳即可得证。平均与最坏两个最优值不一定由同一个实现同时取得。

[发货例子](examples/fulfillment.json) 中，单查库存花 1、查地址花 3、联合查花 3。四种输入权重为 3、3、1、1。先查库存且仅有库存时查地址，平均花 1.75，最坏花 4。联合查询固定花 3，最坏更好。这个例子能检查框架是否把两项目标混为一谈。

### 怎样拒绝虚假的上界

- [源码执行](boundeval/worker.py) 在新进程中导入固定版本，适配器观察真实操作。结果必须与业务参照逐世界一致。相同的可见查询历史必须导致相同的下一步动作或停止结果。照着隐藏答案填一张零读表会被拒绝。
- [证书复核](boundeval/model.py) 重新过滤兼容世界，检查所有可用查询、分支、权重、强制观察、获胜查询和可达性。[审计器](boundeval/audit.py) 根据两套策略各自回放所有输入。
- [Bellman.tla](formal/Bellman.tla) 检查压缩后决策图的深度、分支权重、平均与最坏成本的递推及最小值。四个不同契约分别覆盖 434、190、169 和 325 个状态。将根成本加 1 后要求 TLC 报错。模型没有证明整个 Python 源码正确，观察器可信性、契约覆盖和模型到源码的对应仍需人工审阅。
- [Agent 循环](boundeval/runner.py) 先核对正确性，再比较次数与耗时。至少一组配对耗时改善 5% 且区间下端大于零。若任一组回退超过 10% 且区间上端小于零，拒绝。`review` 只表示进入评审。没有自动提交补丁到上游。

## 重新执行

```sh
python3 -m venv ../.venv-eval
. ../.venv-eval/bin/activate
python -m pip install -r requirements.txt
python check.py --execute
```

上面的命令会从本地固定源码副本重新核对每条真实轨迹、额外输入和上游测试。时钟与 TLC 在这里复查已存结果。下面才是重新搜索、计时并调用 TLC。需要 Java 及 [TLA+ Tools 1.8.0](https://github.com/tlaplus/tlaplus/releases/tag/v1.8.0)，也可去掉 `--tlc` 单独使用 Python 证书核验。

```sh
export TLA_JAR=/absolute/path/to/tla2tools.jar
D=$(mktemp -d)
python -m boundeval run graph "$D/graph" --tlc
python -m boundeval run files "$D/files" --tlc
python -m boundeval run stream "$D/stream" --tlc
python -m boundeval run stream "$D/stream-time" --goal time --patch results/stream_time/review.patch --tlc
python -m boundeval audit "$D/graph" --require-tlc
```

这条负面对照预期返回 1，细节在 `report.json` 内。

```sh
python -m boundeval run volatile "$D/strict" --patch results/files/review.patch --tlc
```

运行结果目录必须全新，耗时会受机器影响。内置 AST 提案器支持两类结构，图和稳定文件实验由它自动生成改动。第三份计时改动来自本次会话中 Codex 的源码分析，使用 `--patch` 送入同一个验证器。`--agent` 支持任意可信本地提案命令，已用两轮录制补丁做协议冒烟测试，没有调用另一个在线模型。详细格式见 [接入指南](ADAPTER.md)。

## 来源与许可

[固定版本清单](fixtures/commits.json) 所列提交来自 [NetworkX](https://github.com/networkx/networkx/tree/4fa222d2fb157e1b7f8c753c9f92e5907d1ddeb4)、[Boltons](https://github.com/mahmoud/boltons/tree/c23dbdadb6fecdf505eb4231559561913b84c13f)、[more-itertools](https://github.com/more-itertools/more-itertools/tree/28ab73678adc39eacc2610bd67c1c4a37def6c28)。[fixtures](fixtures/) 为上游包和目标测试的 git archive 子集，分别包含 LICENSE.txt、LICENSE、LICENSE。保留各上游版权与许可。仅为独立研究，未向上游推送改动。
