# PowerFlex CSI 04　让 Agent 从性能数据找改动

**建议把 [R3](patches/r3.patch) 送到设备较多的 SDC 节点做预发布验证。** 在本地 Dell Mock、每个目录 256 个 SDC 设备、网关不额外等待的环境下，连续 64 卷的配对吞吐增益为 **53.71%**。给每次网关请求加 2 毫秒等待后，增益为 **0.02%**，不能确认整链路加速。单设备 SDC 和 NVMe/TCP 的复测结果也没有排除零收益。

[复核与继续搜索](REPLAY.md)　·　[最终门禁](results/replication/gate.json)　·　[gRPC 原始计时与收据](results/replication/stream/stream.jsonl.gz)　·　[CPU 采样](results/profile/profile.txt)　·　[独立模型](Lookup.tla)

## 从源码到三个候选

按 [Datadog 的 harness-first 实践](https://www.datadoghq.com/blog/ai/harness-first-agents/) 将提案和验收分开。此次提案者是会话里的 Codex。它阅读 [Dell CSI v2.19.0 的 node.go](https://github.com/dell/csi-powerflex/blob/ce06b85937171dc7e6a99e7ac58d9e5bb1865ef6/service/node.go#L578-L624)、[goscaleio v1.25.0](https://github.com/dell/goscaleio/blob/v1.25.0/volume.go#L137-L189)、日志实现和 CPU 样本，直接改真实 Go 文件。三份补丁均从同一提交产生，未调用上一轮的十点改写器。没有接外部模型或 Datadog 服务。

旧包 460 个文件及 `exact_slots` 合同全程锁定。它只给 HTTP 请求数打分，三个候选都通过了正确性检查，API 分数均为 `no-improvement`。另外在生成第一个候选前，固定了[设备场景与独立参照](probe_test.go)、[测量方法](bench.py)和[性能门槛](judge.py)。后来仅修正一次新增吞吐计分的方向，详见下文。

第一份 [pprof](results/profile/cpu.pprof) 在 256 设备、Fatal 日志级别、600 次发布下采到 2.17 CPU 秒。`getMappedVol` 占累计 CPU 样本的 86.18%，其中 `filepath.EvalSymlinks` 占总样本的 83.41%。两者包含关系，不能相加。SDK 读取、排序目录，匹配所有卷，解析每个链接，再排序并构造完整映射。上层仅需要一对系统与卷 ID。

| 轮次 | Agent 的改动 | 6 对探索样本给出的反馈 | 决定 |
|---|---|---|---|
| [R1](patches/r1.patch) | 用 SDK 已有正则入口精确过滤规范 ID | [256 设备发布耗时下降 96.85%，单设备慢 10.17%，分配字节增加 12.51%](results/r1/trial/summary.json) | 淘汰。仍然要读目录和编译正则 |
| [R2](patches/r2.patch) | 每次只解析目标链接，失败回退原扫描 | [256 设备下降 98.58%，单设备未观察到确定回退](results/r2/trial/summary.json)。不论 1 或 256 个设备，每次仍分配约 56 KB | 保留，继续调查固定开销 |
| [R3](patches/r3.patch) | 在 R2 上复用请求 logger，Info 关闭时跳过构造逐字段日志 | [单设备下降 38.93%，256 设备下降 99.01%](results/r3/trial/summary.json)。开启 Info 仍有日志写入成本 | 通过完整复测，进入评审 |

上表使用 Fatal 档的 `NodePublishVolume` 方法耗时，与原版配对。完整复测另外测 Info 档和跨调用吞吐。

## 能快多少

### 整条卷上线链路

同一进程中的一个 CSI 连接连续处理 64 个新卷，依次执行 Create、ControllerPublish、NodeStage、NodePublish。每卷使用独立临时目录。计时前构造无关文件和链接，目标设备在模拟映射后可见。每批用独立进程，AB、BA 交替执行。通过本机 gRPC、真实 SDK、回环 HTTP、Dell 上游 Mock，设备文件与软链接在 Linux 虚拟机中真实创建，挂载和块设备行为模拟。日志级别沿用原 Harness 的 Fatal。

| 场景 | 原版卷/秒 | R3 卷/秒 | 配对增益 | 95% 区组自举区间 |
|---|---:|---:|---:|---:|
| [SDC · 256 设备](results/replication/stream/summary.json) | 174.08 | 259.69 | **+53.71%** | +47.32% 至 +59.26% |
| SDC · 1 设备 | 254.26 | 258.50 | +1.00% | −0.64% 至 +4.94% |
| NVMe/TCP · 1 设备 | 171.59 | 173.88 | +1.05% | −2.17% 至 +7.02% |
| [SDC · 256 设备 · 每请求额外等待 2 ms](results/delay/summary.json) | 26.25 | 26.59 | +0.02% | −1.13% 至 +3.90% |

前 3 行每场景 16 对批次，最后一行 8 对，是额外的时延敏感性检查。列出的速率各取中位数。增益先逐对算 `原版批耗时 / 新版批耗时 − 1`，再取中位数，所以不能用表中两个中位数相除重现。按批次配对重采样 5,000 次，区间仅描述这个实验环境中的波动。每请求等待由 Mock 的 `time.Sleep` 注入，含调度误差。

### 单独计时 NodePublishVolume

[完整复测](results/replication/confirm/summary.json)直接调用 Go 方法，预先完成前三步。每次定时前清空模拟挂载、删除上次目标，定时后校验目标与设备，另外验证末次重放幂等。以下单位为微秒，每格先取进程内中位数，再取 16 个区组的中位数。

| 设备数 | Info 原版 → R3 | 配对耗时降幅 | Fatal 原版 → R3 | 配对耗时降幅 |
|---:|---:|---:|---:|---:|
| 1 | 723 → 702 | 3.74% | 26.95 → 16.17 | 39.30% |
| 32 | 902 → 707 | 22.08% | 217 → 16.15 | 92.55% |
| 256 | 2,383 → 707 | **70.38%** | 1,679 → 16.21 | **99.02%** |
| 1,024 | 7,511 → 733 | 90.18% | 6,681 → 16.71 | 99.75% |

Info 256 设备时，每次分配约从 1.16 MB 降到 36.7 KB。分配统计来自进程级 MemStats 差分，包含循环中的检查与清理。Info 写入虚拟机共享日志文件，绝对耗时受输出介质影响。99% 只适用于特定方法和日志档。

补做了 [R3 相对 R2 的直接对照](results/marginal/summary.json)。256 设备时，日志改动将 Fatal 档耗时再降 30.38%。Info 档分配字节再降 35.55%，耗时增益区间跨零。**若只想评审一个优化思想，优先看 R2 的设备查找。** 完整上游与长批次结果针对合并版 R3，不能直接移植给单独的 R2。

## 如何衡量复杂度

用 `C[协议, 设备数, 日志级别, 调用阶段, 成本项]` 记录成本，分别观察 HTTP、枚举和链接解析工作量、分配、耗时。该索引组织了实测数据与源码推导，没有求一般程序的算术张量秩。前一轮的 [API 下界](../powerflex-go/results/feedback-bound.json) 只约束当前接口和逐次失败等价合同。冷启动 SDC 仍为 7+4+0+0 = 11，NVMe/TCP 仍为 7+5+4+0 = 16，每批 64 卷合计 641 和 961。它们不是墙钟时间下界。

设目录共有 N 项，M 项匹配 SDK 的卷名，L 表示一次链接解析的路径工作量。按固定长度文件名计，原版每次发布的查找包含 O(N log N + M log M + M·L) 工作及 O(N+M) 条目存储。R1 仍需目录枚举排序。R2/R3 成功路径从源码上把用户态目录枚举降到 0，EvalSymlinks 从 M 次降到 1 次，另有一次目录打开、关闭。内核目录索引、文件系统与路径深度仍有成本。**不能推断任意文件系统下严格常数时间。** 设备缺失、断链、权限异常或非标准 ID 走原 SDK，最坏复杂度不变，还可能多一次查找。

## 安全边界与反例

- [R3 的复测](results/replication/gate.json) 在 11,425 条 DST 轨迹中没有失败，37 个具名场景、29 条按请求次序执行的规则均没有差异或豁免。[上游](results/replication/summary.json) 842 个场景、5,994 步、763 项其他服务测试通过，3 项原有跳过。另一次 [Go race 抽样](results/race/summary.json) 覆盖 96 条 actor 记录、62 条 DST 和 2 条 wire，无报告。
- [TLC GoSnapshots](results/replication/proposal.txt) 检查了 1,148 个不同的 Go 观测投影，深度 1。额外的 [Lookup.tla](Lookup.tla) 在查询期间目录稳定、两次查询之间可换盘或变更可读性的模型中检查了 [3,840 个状态](results/model/fresh.txt)。它能分别击穿[丢掉断链](results/model/dropBroken.txt)和[永久缓存设备名](results/model/memoize.txt)。这两项为模型负例，没有冒充失败的 Go 补丁。
- 每个补充测试二进制还与原 SDK 比对 18 个文件系统样例，包括相对链接、断链、循环、换盘、删除和异常 ID。双批次加额外时延共对照 13,312 个卷的可观察记录，覆盖返回字段、HTTP 记录、映射和挂载。Info 日志按进程比较消息与字段的多重集，忽略时间、临时路径、运行时资源计数与 map 输出顺序。
- 生产快路径依赖 Linux 区分大小写、目录正常可枚举和当前 SDK 的固定命名格式。只接受两个 16 位小写十六进制 ID。打开目录成功不保证后续列举一定成功。并发 udev 更新、读取中途 I/O 错误、大小写折叠文件系统、运行期间切换日志输出和真实阵列均未穷尽。共享函数也用于卸载等路径，专项压力与计时集中在发布。TLC 检查有限抽象，没有证明全部 Go 执行正确。
- 复测使用旧包记录的公共模块校验与 common.pb.go 两个长度字节的兼容调整，详见 [环境说明](../powerflex-go/REPRODUCE.md)。补丁没有修改 SDK、测试、部署文件或线上驱动。建议在真实节点验证名称约定、故障与设备变更并发、生产日志配置和实际网关等待后再决定是否合入。

## 为什么保留一次错误裁决

首次完整跑的[附加评分器](history/bench.py.v1)把吞吐比写成原版速率除以新速率，记录为 [−33.85%](results/full/stream/summary.json) 和 [no-throughput-win](results/full/performance.json)。它与两臂速率方向矛盾。[修复](history/scoring.diff)只交换吞吐比的分子分母，方法耗时、验收规则、门槛和 Go 补丁均未动。[同一批重算](results/full/stream/rescored.json)为 +51.17%（45.46% 至 54.25%）。修正后重新锁定，再从固定提交编译并重跑所有完整门槛，得到 +53.71% 和 [review](results/replication/performance.json)。离线审计另用原始纳秒差除以新耗时复核方向。旧 HTTP 评分全程保留 `no-improvement`。
