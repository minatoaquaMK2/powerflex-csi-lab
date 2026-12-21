# PowerFlex CSI Lab

**在正确性约束下，程序离最低执行成本有多远？**

[交互式 GitHub Pages](https://minatoaquamk2.github.io/powerflex-csi-lab/) · [方法论与推导](METHODOLOGY.md) · [优化后的驱动](driver/service/node.go) · [R3 补丁](powerflex-open/patches/r3.patch) · [完整结果](powerflex-open/README.md)

我们从算术张量几何中“共享信息需要付出什么代价”的问题出发，用不可区分性论证和最小命中集计算必要的 API 调用，再借鉴 [Datadog 的 Harness-first 实践](https://www.datadoghq.com/blog/ai/harness-first-agents/)，让 Coding Agent 在固定的验收条件下读源码、分析 CPU 样本、提出补丁，并根据失败和性能反馈迭代。

**同一个驱动，两个不同的问题。**

1. 网关请求能省几次？在单 RPC 内相关状态稳定等假设下，SDC 从 11 次降到 7 次，NVMe/TCP 从 16 次降到 10 次。保留逐次读取的可观察故障后，条件下界回到 11 和 16 次。
2. 不减请求能不能更快？能。节点发布为了找一个设备解析整个目录的匹配链接。直接解析目标链接并复用请求日志对象后，密集 SDC 场景的配对吞吐提高 **53.71%**。给每个网关请求增加 2 ms 等待，增益接近零。

## 新实验 · 通用 Coding Agent Eval

[切换三个仓库的实测结果](https://minatoaquamk2.github.io/powerflex-csi-lab/eval.html) · [框架、数学定义与接入方法](eval/README.md)

在 NetworkX、Boltons、more-itertools 上，用可执行规范求自适应查询的平均与最坏下界，从真实源码轨迹提取上界。一个文件类型缓存补丁在稳定契约下通过，在允许编码变化后被同一验收器拒绝。迭代器在查询次数已最优时仍能降低耗时。运行 `cd eval && python3 check.py` 即可离线复核。

## 结果与适用范围

| 64 卷 CSI gRPC 顺序批次 | 原版卷/秒 | R3 卷/秒 | 配对增益 | 95% 自举区间 |
|---|---:|---:|---:|---:|
| SDC，256 设备 | 174.08 | 259.69 | +53.71% | +47.32% 至 +59.26% |
| SDC，1 设备 | 254.26 | 258.50 | +1.00% | −0.64% 至 +4.94% |
| NVMe/TCP，1 设备 | 171.59 | 173.88 | +1.05% | −2.17% 至 +7.02% |
| SDC，256 设备，每请求 +2 ms | 26.25 | 26.59 | +0.02% | −1.13% 至 +3.90% |

[完整复测](powerflex-open/results/replication/stream/summary.json)每场景 16 对，[额外时延实验](powerflex-open/results/delay/summary.json) 8 对。两臂各取中位数，增益按每对单独算比值后取中位数。测量使用 Linux 虚拟机中的真实 Go 驱动、SDK、回环 HTTP、gRPC 和 Dell Mock。块设备与挂载行为模拟。没有在真实阵列上验证。

[最终验收](powerflex-open/results/replication/gate.json)覆盖 11,425 条 DST 轨迹、37 个具名场景和 29 条按序注入规则，未发现差异。TLC 检查 1,148 个不同实现投影，另有 [3,840 个设备查找模型状态](powerflex-open/results/model/fresh.txt)。[上游套件](powerflex-open/results/replication/summary.json)通过 842 个场景、5,994 步和 763 项其他服务测试，保留 3 项跳过。结论限于这些模型与工作负载。R3 仍需评审，尤其是目录并发变更、权限、设备名称及其他调用者。

## 从哪里读起

| 路径 | 内容 |
|---|---|
| [METHODOLOGY.md](METHODOLOGY.md) | 可迁移的推导、反例、Agent 工作流程和实验记录模板 |
| [projection/](projection/) | 早期投影、需求规格、求解器、模拟器及生成代码 |
| [powerflex-go/](powerflex-go/) | 真实 Go 构建、上游 Mock、确定性模拟测试、TLA+ 模型、受限搜索、HTTP 下界 |
| [powerflex-go/upstream/](powerflex-go/upstream/) | 未修改的 Dell CSI 固定提交和 goscaleio v1.25.0 归档 |
| [driver/](driver/) | 完整 Dell CSI v2.19.0 源码树，已应用 R3。实验仅改动 service/node.go |
| [powerflex-open/](powerflex-open/) | 三次开放提案、固定验证器、差分检查、原始样本、反例、评分器修正和复测 |
| [docs/](docs/) | Pages 静态站点，含两份可交互的历史实验报告 |
| [scripts/](scripts/) | 复核源码与图表的工具 |

## 离线核对

使用 Python 3.12+ 与 Git，在仓库根目录运行。无需 Go、模型服务、云账户或存储设备。

```sh
python3 scripts/check.py
```

如需完整重算早期 Go 实验的保存轨迹，再运行 `python3 powerflex-go/lab.py audit`。重编译和复跑需要 [环境与依赖说明](powerflex-go/REPRODUCE.md) 以及 [开放搜索复现步骤](powerflex-open/REPLAY.md)。在一次性测试环境运行。验收器从原始归档或固定提交开始，不要把补丁再应用到 `driver/`。使用独立 modfile 和公共模块校验记录，基线和候选共享 common.pb.go 两个长度字节的兼容调整。

**复现边界**　本次由 Codex 会话实际逐轮分析和提案。离线测试重放已记录的候选，自动循环接口需另接可信本地 Agent。分数只比较给定契约。首次附加吞吐比公式方向错误，保留了[更正记录](powerflex-open/history/scoring.diff)和两套复测数据。

## 来源与归属

基于 [dell/csi-powerflex](https://github.com/dell/csi-powerflex/tree/ce06b85937171dc7e6a99e7ac58d9e5bb1865ef6) 与 [dell/goscaleio](https://github.com/dell/goscaleio/tree/v1.25.0)。独立实验，与 Dell、Datadog、OpenAI 无官方隶属关系。上游文件保留其版权和许可证，见 [NOTICE](NOTICE) 和 [LICENSE](LICENSE)。本仓库包含 CSI 相关的源码、SDK 归档和实验材料，PowerFlex 商用存储后端不在其中。
