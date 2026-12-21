# 让下一轮 Coding Agent 接着做

## 最短路径

在包含 `lab.py` 的目录运行。可先用 `python3 lab.py audit` 离线核对证据，重建环境请先读 [复现说明](REPRODUCE.md)。下列命令需要已配置好 `TLA_JAR`，工作目录指向包外新目录。

```sh
export WORK=../pf-next
python3 lab.py prepare --work "$WORK"
python3 lab.py climb --mode pool_fault --work "$WORK" --upstream
```

最后一条命令自行生成、编译和测试 10 份静态 Go 补丁，保留通过且更便宜的版本。在 `$WORK/climb/pool_fault` 读取 `trials.json`、`checks/`、`proposals/`、`result.json` 和 `winner.patch`。如果没有改动通过，则 `winner` 为 null，没有安装或写出空补丁。改成 `--mode all` 可从原版开始分别运行五套条件。每次重跑同一条件换一个空白工作目录。

**选择依据。** 每轮从原版 HTTP 响应字节总量最高的未试位置开始，字节相同时按 [KEYS](agent/rewrite.py) 顺序。以当前保留的代码为起点，每份新 diff 针对同一干净提交。先用冻结的 DST 和独立规格验收。合格时检查 Dell Mock 正常观察、两组 gRPC 与 TLC 投影，再比较请求数。任一协议增加或两边都没有减少，回退到此前版本。`--upstream` 最后对所选版本重跑上游原有服务测试。命令遇到工具错误会中止，不能把编译错误计作有效反例或认可未走完的版本。

[逐条件重跑](results/climb/) 与 [最初快速搜索](results/online.json) 对应两次不同的实验。快搜索以 `churn` 为目标，正常请求数之和减少即保留。重新跑五档时采用逐协议不回退的规则。提案器不读取已知最优补丁或穷举矩阵。独立验收程序读取已核对的下界，防止低于已建模必要条件的数字被当成优化。两种搜索都是受限语法，无法穷尽所有 Go 实现。

## 给一个新的 Agent 的任务

> 在固定的 Dell CSI 提交上，只改已有的 `service/*.go` 非测试生产文件。准备一份可独立应用的统一差异，优化单系统、预探测、8 GiB 单写裸块卷的 C → A → S → P 路径。以 `pool_fault` 为研究目标，另报 `exact_slots` 诊断。先核对返回字段、错误、写入尝试与效果、调用顺序和重试，再比较两种协议冷启动成本和相关负载的墙钟时间。把不满足的契约和可重放反例保留在结论里。
>
> 不改验收器、依赖、订正记录、冻结文件、测试、计数器或基线。不要根据用例名、种子、测试开关、固定卷名、固定地址或模拟数据分支。不得跳过写入、伪造回执、跨操作共享易变状态，或以未计数的副通道替代网关读取。每轮只提出一个可解释的改变。结果低于模型下界时先解释它增加了哪种信息，或哪项原假设不再成立。
>
> 若需要批量接口、条件写、设备失效通知或更弱的故障承诺，把该提案作为独立的架构选择，写明新旧契约。不要改掉失败的测试来认可提案。

### 自己写一个不同的 Go 补丁

```sh
# 在包外创建候选 checkout，保留 $WORK/orig 不变
git clone --local --no-hardlinks "$WORK/orig" ../pf-edit
# 编辑 ../pf-edit/service 下的生产 Go 文件，格式化改动，再生成统一差异
git -C ../pf-edit diff HEAD -- service > ../candidate.patch

# 快验收，通过后做更贵的验证
python3 lab.py gate --work "$WORK" --mode pool_fault --patch ../candidate.patch
python3 lab.py gate --work "$WORK" --mode pool_fault --patch ../candidate.patch --deep --upstream
python3 lab.py gate --work "$WORK" --mode exact_slots --patch ../candidate.patch --deep
```

可用 [pool_fault.patch](patches/pool_fault.patch) 代替示例的 `../candidate.patch`。只对已审阅的本地代码运行这些命令，脚本会编译并执行补丁。`gate` 的验证范围比 `experiment` 小。后者还会验证留出调度、独立搜索构建、连续卷、并发、其他离线包和墙钟统计。它会自行生成内置候选，不会自动接收外部 diff。新增改写应先接入受控实验，再提供相应留出集、基线、成本与执行日志。更改读取种类之前先查看 [classify](verify/formal.py)、[shadow](verify/shadow.py) 和 [规则](contract/ledger.json)。

### 读取验收结果

| JSON 字段 | 如何判断 |
|---|---|
| `patch_sha256`、`mode`、`tested`、`seeds` | 确认评的是同一份补丁、哪档条件和多少个用例。`seeds` 是每协议的追加数 |
| `failures`、`schedule`、`violation` | 前者只统计 DST，失败保留一条可重现的调度。`totals: null` 表示快速正确性失败，未进入正常成本测量 |
| `grpc.rejected`、`grpc.waived` | 按用途的 37 项中不允许与显式放宽的差异。放宽要求删除的用途在该档允许、故障确实没有注入 |
| `grpc.ordered` | 另一组 29 条相同网关规则。`required` 仅在 `exact_slots` 为真。其他档位的非零差异也要报告 |
| `tlc.detected`、`tlc.distinct`、`upstream` | 本轮 Go 投影通过情况、去重记录数及原服务测试。字段缺失表示未执行相应阶段 |
| `decision` | `keep-for-review` 表示已选测试通过且比原版少请求。`reject` 表示不合格。`no-improvement` 代表未达到请求数目标，可能仍有其他维度可测 |
| `directory` | 本地验收目录，内含 `verdict.json`、调度、DST、可选的 gRPC、TLC 和上游记录。已交付 JSON 副本删除了机器路径。`seconds` 只计快速阶段 |

退出码 0 表示 `gate` 选中待评审补丁。返回 1 时检查最终 JSON。进程异常或没有最终 `decision` 则先修复运行环境，不能当作已确认的语义反例。`replay` 的退出码 0 表示指定执行与该用例的预期一致，即使预期本身是失败的 CSI 请求。

### 四个真实判定

| 输入与条件 | 判定 | 如何复核 |
|---|---|---|
| `churn.patch` 放到 `pool_fault` | [拒绝](results/gates/receipt.json) | 2,425 条中失败 4 条。看 [单例](results/gates/receipt-evidence.json)，反查失败应返回空池名，候选给出 Gold |
| `pool_fault.patch` 放到 `pool_fault` | [待评审](results/gates/candidate.json) | 2,425 个 DST、571 条投影和上游套件通过。按用途豁免 1 条，按序号诊断差异 4 条 |
| 同一份补丁放到 `exact_slots` | [拒绝](results/gates/strict.json) | 同一批 DST 都通过，实际 gRPC 比较失败。查看 [双向原始记录](results/gates/strict-grpc.json) |
| 保留 GET 的本地字段比较放到 `exact_slots` | [无调用收益](results/gates/neutral.json) | 5,425 条 DST、两组 gRPC 和 897 条投影通过，仍是 11 / 16。另有独立的 [CPU 实验](results/direct/decision.json) |

所有判定均为实验输出。改动能否进入代码评审，取决于列表稳定性、作用分支、故障契约以及真实设备约束。上游默认测试通过只覆盖已运行的用例。
