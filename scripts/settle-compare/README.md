# macOS settle 对照：只重建隔离的 release

此目录只准备制品；不启动桌面会话，不改 MCP 配置。标准 stdio host 在 [Runtime::step](../../src/runtime/runtime.rs#L282-L287) 固定使用生产配置。直接在 example 中构造 StepContext 虽能注入等待值，却不能证明同一真实 host 路径。这里对同一提交做两次 **locked、offline、release** 构建：A 原样 300 ms；B 只在临时包中把 [SETTLE_DELAY](../../src/runtime/session.rs#L27-L28) 改为 0。二者复用同一临时绝对路径、构建缓存、工具链与编译选项。常规构建、安装路径、环境默认和外部 MCP schema 均不变。

## 制备和验证（不碰桌面）

在仓库根、同一 macOS 主机运行；使用 Python 3.12+、Rust、Git，以及已缓存的 Cargo 依赖。只接受可信提交；未提交改动不进快照。输出目录必须是**新目录**，不要传生产路径。只使用两个可执行文件及完整 manifest 均已生成的成功构建；失败后换新输出目录。

```sh
REV=$(git rev-parse HEAD)
OUT="$PWD/target/settle-compare-$(git rev-parse --short=7 "$REV")"
python3 -B scripts/settle-compare/build.py --rev "$REV" --out "$OUT"
python3 -B -m unittest discover -s scripts/settle-compare -v
shasum -a 256 "$OUT/300ms/kss-computer-use" "$OUT/0ms/kss-computer-use"
```

[构建器](build.py)生成的 manifest.json 提供源码 commit、锁文件与归档 SHA256、两份修改点源码和可执行文件的 SHA256、release mock describe 身份。不要用另一个工作目录的 release 或 debug 代替 A；相同包版本并不能证明同一源码。二进制 SHA 不承诺跨不同构建目录可复现。

以下只验证单变量确实生效，不测 GUI；现有 [工作流脚本](../benchmark_workflow.py) 显式使用内存 mock 后端，初图后依次做 3 个相同的单步，不绕过 MCP。此处 KSS 计时不改变等待策略，总是两臂同时打开或同时关闭。计时文件必须是全新绝对路径：

```sh
SMOKE=$(mktemp -d "$OUT/mock-smoke.XXXXXX")
for ARM in 300ms 0ms; do
  KSS_COMPUTER_USE_TIMING=1 KSS_COMPUTER_USE_TIMING_FILE="$SMOKE/$ARM.log" \
    python3 -B scripts/benchmark_workflow.py --groups new-release --samples 1 \
    --new-release "$OUT/$ARM/kss-computer-use" > "$SMOKE/$ARM.json" || exit 1
done
```

两份 JSON 应各有 opens=1、closes=1、steps=3、observes=1、images=4；每个日志应各有三个 stage=settle（300ms 通常略超 300000 µs，0ms 近零）。计时日志可能丢样；缺少阶段不是零。

## 给唯一桌面操作者的协议（只限自有离线夹具）

* 两个实验进程均以绝对路径 **无参数** 运行标准本地 stdio JSON-RPC；不使用 mock、私有 session API、截屏旁路或共享 desktop lease。分别用 computer_describe 的 build.executable、debug_assertions=false、platform 与制品 hash 核对实际装载身份。在一臂 close 且 cleanup 成功、进程已退出后才打开另一臂；不要把实验路径写入生产配置。
* 同一模型/档位、提示、图像交付、分辨率、夹具动作及状态延迟；冻结每种任务、过渡时长、重复数及顺序。按配对 ABBA/BAAB 或平衡顺序，热身另记。每趟从可视复位页建立新依据，对同一可见起点发出同一类型单步，保留 **step 原生末图**，不是随后 observe 的图。操作人只根据当次新图判断，不由时序、DOM/AX、历史坐标、OCR 或隐藏 fixture 状态替模型决策。
* 预定对称的失败与补图规则。不稳定 / 歧义 / 遮挡 / 旧状态不继续输入；可以重新 observe，从最新依据核验。分别记录首图可用率、错误的“已稳定”判断、实际补图次数和耗时、最终成功/放弃；partial/unknown 不重放。若另取晚图做裁判，对两臂同样延迟取样并与带试次号的已知最终状态对照；不得将裁判额外 RPC 计为模型主动补图、或将 full PNG 相等当语义稳定。
* 计时从客户端单步发出到完整末图收到；补图策略另算从该次单步发出至获得可用图，以及包含模型决策/完成动作的墙钟（若实际测了）。配对记录每个试次，保留失败/无法判断；不要从 300 ms 减法推算收益。0 ms 是 [dispatch 后的配置休眠](../../src/runtime/execute.rs#L305-L318) 为零，并非 OS/采图/编码/交付为零；[settled](../../src/runtime/session.rs#L665-L675) 只说明该休眠走完，不是 UI 真值。
