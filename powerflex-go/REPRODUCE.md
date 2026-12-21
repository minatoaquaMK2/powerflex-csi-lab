# 如何重跑

在解压后包含 `lab.py` 的目录中打开终端。示例的工作目录均在包外，使用新目录以免混合两轮结果。完整运行不需要 Kubernetes、Dell 帐号、云服务、API 密钥或真实块设备。

## 只复核已交付的记录

Python 3.12+ 标准库即可，本次为 3.14.6。不要加 `-O`。离线审计不构建或执行候选程序。

```sh
python3 lab.py audit --quick
python3 lab.py audit
# 可选，需要 Node.js，核对报告事件处理和全部组合
node report/check.js
```

快速版核对散列、请求数、下界、候选选择、失败样例、gRPC、连续卷与上游结果。完整版还会解压全量搜索行，重算反例驱动搜索，重新生成并核对验证输入，逐对运行 Python 规格，检查效果与时钟，重算区组统计。审计验证已保存的记录，不能替代重新编译和运行 Go 或 TLC。报告可用 `python3 report/build.py --output ../report-copy.html` 从记录重新生成。

包内 [upstream](upstream/) 有从固定提交导出的完整 CSI 仓库快照和公开 Go 模块缓存中的 SDK 压缩包。以下命令核对快照、解压到空目录并用 Git 检查 4 个静态补丁是否适用，不自动把它们装到驱动里。

```sh
python3 lab.py extract --work ../pf-source
```

源码参考目录为 `../pf-source/csi-powerflex` 与 `../pf-source/github.com/dell/goscaleio@v1.25.0`。压缩包保留原有许可证，另见 [LICENSE](LICENSE)。`runner/source.json` 列出 19 个关键文件，离线核对其中驱动和 SDK 的 18 个 Git blob。联网准备步骤另核对 CSI v1.12.0 的 `spec.md`。

## 只重做 TLC

准备 Java 21 和 [TLA+ Tools v1.8.0](https://github.com/tlaplus/tlaplus/releases/tag/v1.8.0) 的 `tla2tools.jar`，也可同时准备 [v1.7.4](https://github.com/tlaplus/tlaplus/releases/tag/v1.7.4)。使用 jar 文件的实际绝对路径。`JAVA` 可选，默认使用 PATH 的 `java`。

```sh
export TLA_JAR=/absolute/path/tla2tools.jar
python3 lab.py models --work ../pf-models
# 同时跨版本核对旧模型时另选空目录
python3 lab.py models --work ../pf-models-two --legacy-jar /absolute/path/tla2tools-1.7.4.jar
```

命令从包内 Go 轨迹重新抽取投影和反例，生成策略与配置，检查 TLC 返回的具体不变量和状态数。1.7.4 用于三种原始策略的交叉核对，JSON 轨迹模型使用 1.8.0。两个 jar 的 SHA-256 在 `lab.py` 离线固定。

| 版本 | SHA-256 |
|---|---|
| 1.8.0 | `b6cd3c359d6b9f5ee8af6699fb8e0e87606cbbff644954fbe79fd8f4b68da6f7` |
| 1.7.4 | `936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88` |

## 重新编译与运行

需要 Git、Go（能获取 `go1.27.5` 工具链）、Python、tar、curl 和 Java 21。准备阶段访问 GitHub、Go 模块源及校验数据库。建议预留 10 GiB 以上工作空间，Go 模块和编译缓存另计。程序沿用当前 Go 工具链缓存。完整仓库与模块不会提交、推送或部署。仅执行自己信任的源码与补丁。

- **本次实际环境**为 Apple Silicon，宿主使用 Xcode 命令行工具。Go 交叉编译 Linux arm64。在 macOS 上原生构建 Linux 存储依赖不可用。随包 `runner/mac` 使用 Virtualization.framework、clang、codesign、cpio 和固定散列的 Alpine 3.22.8 arm64 镜像与 Git 包。临时虚拟机使用 4 vCPU、3 GiB 内存、回环和一个未接外网的虚拟网卡。仅挂载本轮输入和输出。`-race` 另取固定散列的 Zig 0.15.2 与 Debian glibc，在来宾运行。没有给驱动接入宿主设备或真实控制面。
- **可选原生 Linux 路径**仅在一次性测试容器或虚拟机内设置 `PF_DISPOSABLE_LINUX=1`。环境需要 Git、可用的本地地址、回环端口、可写测试文件系统、可执行临时目录以及启用 race 时的 C 工具链。此路径由程序提供，本轮没有另在原生 Linux 宿主复跑。不要在生产存储节点直接跑上游测试。
- 上游默认 Godog 和顶层测试拆成两个进程运行。未传入硬件测试标签，未运行 Kubernetes e2e。完整命令的时间主要花在对原版、单项变异和获选补丁逐一运行未经修改的上游测试。

```sh
export WORK=../pf-agent
python3 lab.py prepare --work "$WORK"
python3 lab.py climb --work "$WORK" --mode all --upstream
python3 lab.py gate --work "$WORK" --mode churn --patch patches/churn.patch --deep --upstream
python3 lab.py gate --work "$WORK" --mode pool_fault --patch patches/pool_fault.patch --deep
```

以下两条用于核对验收器是否会拒绝不兼容改动，**预期退出码为 1**。

```sh
python3 lab.py gate --work "$WORK" --mode pool_fault --patch patches/churn.patch
python3 lab.py gate --work "$WORK" --mode exact_slots --patch patches/pool_fault.patch
```

`gate` 默认跑快速 DST 和正常 Dell Mock 路径。`--deep` 追加按用途的 37 条本地 gRPC 路径、按网关序号的 29 条对照及候选 Go 投影 TLC，`--upstream` 追加两套服务测试。指定 `exact_slots` 时即使没有 `--deep` 也会比较两组 gRPC 故障，任一差异都拒绝。前 4 档把后一组额外结果单列为诊断。外部补丁必须只改已有的 `service/*.go` 生产文件。此入口适用于实验中可识别的读写接口与时序。若新增网关原语或重排接口，应先复核对应观察模型。非零退出也可能是构建或环境错误，请看 JSON 判定和运行日志。一次工作目录串行跑，避免共用同名二进制。

### 重放

```sh
# 第一次尝试复用主机 ID，预期返回 1，输出 wrong-owner
python3 lab.py replay --work "$WORK" --trial 1
# 对同一输入重播原版，预期返回 0
python3 lab.py replay --work "$WORK" --trial 1 --baseline
python3 lab.py replay --work "$WORK" --mode churn --protocol nvme --case rotate
python3 lab.py replay --work "$WORK" --mode churn --protocol sdc --seed 714006
python3 lab.py replay --work "$WORK" --mode pool_fault --protocol nvme --seed 952618
# 当前补丁超出保证范围，预期看到池名回执差异
python3 lab.py replay --work "$WORK" --mode churn --protocol nvme --case outside-rename
```

`--trial` 按 1 开始编号，拒绝项默认加载当时的补丁和失败输入，保留项使用正常输入。`replay` 只重放指定调度。`rotate` 之类的预期拒绝是正确结果，只要与规格一致就返回 0。`outside-stale` 和 `outside-oldID` 是额外挑战，原版本身也会违反加强的归属要求。第二次主机列表的 503 属于外部协议测试，用 `gate --mode exact_slots` 或 `results/rpc.json.gz` 复查。

### 从头再跑搜索和验证

```sh
# 所有组合和模型，缩短留出集与计时，省略大套上游测试
python3 lab.py experiment --work ../pf-fast --quick
python3 lab.py audit --results ../pf-fast/final

# 完整主实验
python3 lab.py experiment --work ../pf-full --race
python3 lab.py audit --results ../pf-full/final
python3 -m verify.replication ../pf-full/final

# 按网关序号的独立复核，6 个版本分别使用同一组规则
python3 lab.py ordered --work ../pf-ordered

# 复用一条 CSI gRPC 连接，连续创建、发布、准备和绑定 64 个新卷
python3 lab.py stream --work ../pf-stream

# 两个独立性能问题
python3 lab.py scale --work ../pf-scale
python3 lab.py direct --work ../pf-direct
```

`experiment` 在新目录自动执行准备，输出到 `final`。`--quick` 仍保留所有搜索组合与 10 轮静态提案。完整模式执行服务套件、单点变异、整驱动构建和其他 8 个离线包。附加 `--legacy-jar` 进行旧版 TLC 交叉核对。非必需的 `--proto-python` 可指定安装了 `grpcio-tools==1.86.1` 和 `protobuf==7.37.1` 的 Python 解释器，重新从 `common.proto` 生成描述符验证字节。也可单独运行以下步骤。

```sh
python3 -m venv ../pf-proto-env
../pf-proto-env/bin/python -m pip install grpcio-tools==1.86.1 protobuf==7.37.1
../pf-proto-env/bin/python runner/proto_check.py "$WORK"
```

`ordered` 使用交付补丁，输入和输出在 `ordered/evidence/ordered.json.gz`，分析结果在 `ordered/evidence/ordered.json`。`stream` 的原始 gRPC 批次与统计量在 `stream/evidence`，会与已验证的逐卷直接调用逐字段核对。`scale` 是只测 NVMe 发布的两个版本对照，产物在 `scaling-results`。`direct` 会先按严格条件跑静态补丁、gRPC、TLC 及上游服务套件，然后才跑另一次独立的字段比较对照，产物在 `cpu-results/direct`。若成绩不足，命令仍可成功完成，`decision.json` 记录 `keep: false`。保留的首次 `direct/gate.json` 来自加入按序号对照之前，附加结果单独保存在 `results/ordered.json`。

## 两处构建适配和一个测试插桩

1. 固定提交 `ce06b85937171dc7e6a99e7ac58d9e5bb1865ef6` 的 `go.mod` 与 `go.sum` 按原始字节校验。实测 12 个 Dell 模块的 24 条校验记录与公开来源不一致。保留 [原始值](runner/dell.upstream.sum) 和 [公开值](runner/dell.public.sum)。`runner/prepare.py` 在单独目录按原版本下载，检查公开校验数据库配置及精确散列集合，再用独立 `-modfile` 和 `go mod verify` 构建。没有关闭校验或修改原 checkout 的 go.sum。未知差异来源，不对上游发布链作推断。
2. `common@v1.13.0/common.pb.go` 原始描述符的 FileOptions 和 go_package 两个长度字节与包名长度不符。临时模块副本仅把 93、91 改为 44、42。与独立 protoc 生成的 413 字节描述符完全一致，见 [descriptor.json](results/descriptor.json)。基线和所有补丁共享同一适配。它与从未调整的完整官方二进制仍有区别。
3. 仅 DST 构建在 goscaleio 副本额外加入两个有 `pfdst` 构建标签的 Transport 注入函数。不会改写原有 SDK Go 文件。原始 SDK 的回环 HTTP、真实 gRPC、常规计时、驱动构建及默认上游测试均不依赖这两个函数。`runner/build.py` 把实验测试文件只复制进单次编译的服务源码目录。`-race` 合并的抽样检查使用带注入点的测试构建。

第一次跨目录比对发现 Go 构建元数据中的绝对模块替换路径会改变二进制散列。现按临时源码树的相对位置引用 `../common`，独立执行 `go build -trimpath -buildvcs=false`。修正后原版与 4 个候选的整驱动二进制在两个目录分别重建，5 对均逐字节一致。主测试、静态补丁和原版源码本身未因此改变。复验时架构、Go 版本或环境不同仍可能产生不同散列。

[replication.json](results/replication.json) 保存两次实验的逐项比较。完全相同的大型轨迹在包中仅留一份。另保留 [第二轮原始墙钟样本](results/repeat/latency.csv) 和包含独立耗时的摘要。编译、测试耗时与测量统计不要求相同，具名测试允许运行顺序不同。未将重复运行并入主要样本统计。
