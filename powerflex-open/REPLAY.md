# 复查与下一轮搜索

解压后保留同级目录 `powerflex-open` 和 `powerflex-go`，以下命令均在前者运行。本包不依赖先前的聊天记录。不要把测试接到真实存储。上游测试依赖临时文件系统和本地端口。使用 Apple Silicon 上的独立 Linux 虚拟机，或按旧包说明在一次性 Linux 虚拟机中运行。

## 只读复核

Python 3.12+，标准库即可。第一条核对旧包，第二条重算每批计时、全部 gRPC 收据、日志记录和附加时延实验，并独立用批次纳秒数验证吞吐比值。第三条通过本地录制的三轮输入输出测试 Agent 接口的反馈与淘汰逻辑。第三条不会调用模型或编译 Go。

```sh
export PYTHONDONTWRITEBYTECODE=1
python3 ../powerflex-go/lab.py audit --quick
python3 audit.py
python3 test_loop.py
```

## 干净构建

按 [03 环境说明](../powerflex-go/REPRODUCE.md) 安装 Go、Java 和指定散列的 TLA+ Tools 1.8.0，设置 `TLA_JAR`。本次 Go 1.27.5、Linux arm64。Mac 的 guest 由旧包准备。原提交的 Dell 模块校验记录与公开记录有 24 处差异，沿用 03 的独立 modfile 和公共校验记录，基线与所有候选一致，未写回原始 go.sum。构建前请阅读旧包的依赖与生成文件说明。原始源码归档在 [upstream](../powerflex-go/upstream/)。

```sh
export PF_WORK="$PWD/../../pf-run-new"
export GOMAXPROCS=4
D="$PF_WORK/results04"
mkdir -p "$D"
python3 ../powerflex-go/lab.py prepare --work "$PF_WORK"
python3 bench.py scan "$D/scan"
python3 bench.py profile "$D/profile"
python3 judge.py patches/r1.patch "$D/r1"
python3 judge.py patches/r2.patch "$D/r2"
python3 judge.py patches/r3.patch "$D/r3"
python3 judge.py patches/r3.patch "$D/final" --full
python3 model.py "$D/tlc"
python3 race.py patches/r3.patch "$D/race"
python3 latency.py patches/r3.patch "$D/delay"
python3 bench.py trial "$D/marginal" patches/r3.patch --vs patches/r2.patch
```

每个输出目录必须全新，同一个 `PF_WORK` 串行使用。每个补丁相对同一原始提交，不能叠加。`judge.py` 以 1 表示淘汰，第一轮在本机触发了性能回退，新机器的裁决可能不同。构建失败、缺少输出或进程异常均不能计入通过。检查 `gate.json`、`performance.json` 和标准错误。旧 Harness 自己的 `gate_exit=1` 还包含通过正确性但 HTTP 数不变的情况。

`judge.py` 调用旧版 `lab.py gate --mode exact_slots --deep`，快速轮每协议另加 500 个种子。完整轮每协议另加 5,000，增加 `--upstream`、16 对方法计时和每场景 16 对 gRPC 批次。它检查旧包的 460 项散列、旧清单的固定散列和测量文件锁。补丁限已有的 `service/*.go` 生产文件。所有源代码都应事先审阅，散列只能检测内容变化，不能代替运行隔离。

## 让 Coding Agent 自主继续

本次提案者是当前会话的 Codex。每次从原版导出完整 diff，读取前轮的 gate、计时和源码，再作选择。`judge.py` 独立接受任意符合上述目录边界的 diff，没有编辑模板或 10 位掩码。以后可让当前会话中的 Agent 直接这样工作，也可把自己的可信本地 Agent 接到 [loop.py](loop.py)。

```sh
python3 loop.py "$D/search" --rounds 5 -- /absolute/path/to/local-agent-adapter
```

最后的路径是调用者已有的本地程序，非本包内置模型。程序从 stdin 读任务，工作目录是干净的原始源码快照，无需 Git 历史。可读入上轮补丁、当前优胜者、计时、失败信息与 pprof。stdout 仅写相对原版的完整 git diff 或 `STOP`。诊断写 stderr。包装器会实际启动指定命令并编译返回的代码。只连接可信适配器，推荐整个流程在一次性环境运行。它不会主动上传代码或开启 PR。

新循环按两档 256 设备耗时降幅的较小值排序，平局比较单设备 Fatal。只有保住控制组的候选才能进入排序，最后再跑完整门槛。排名是相对原版的探索性筛选，没有声称相邻候选差异显著。最终不合格就不导出 `review.patch`。此次由当前 Codex 会话逐轮运行验证器，自动适配器另用录制材料做了接口测试，没有额外调第二个模型。

## 反馈示例

- `results/r1/performance.json` 为 `control-regression`。单条路径回退能推翻密集环境的大收益。
- `results/r2/trial/summary.json` 说明剩余分配几乎不随设备数变化。根据源码继续跟踪每请求的上下文日志。
- `results/full/stream/summary.json` 保留早期吞吐反向计分。正确复算看 `rescored.json`。`results/replication` 是修正公式后全新运行。原始耗时和候选补丁没有被替换。
- `history/lock.scan` 对应首次扫描与 pprof，加入评判代码后为 `history/lock.v1`。修正后的 `lock.sha256` 与 v1 的代码差异只在 [这一行](history/scoring.diff)。冻结的 03 全程相同。
