# Observe 性能复测：先认准二进制，再看延迟

### 1. 确认测谁（不打开桌面）

在仓库根目录重建并查看纯 CLI 诊断：

```sh
cargo build --release --bin kss-computer-use
./target/release/kss-computer-use --mock-backend --describe
```

看 `build.executable`、`package_version`、`os`、`arch` 和 `debug_assertions`。后者是**实际编译开关**而非根据路径猜的 profile：常规 dev 为 true，常规 release 为 false；自定义 profile 可以覆盖它。要判断已经连接的本地 MCP host，检查其 `computer_describe` 的 `build`，而不只是配置里的命令；文件替换也不代表正在运行的进程自动更新。应按 MCP 客户端正常流程重新连接。真实 debug host 启动会在 **stderr** 提醒，MCP 的 stdout 只用于协议。

### 2. 复测 1 冷 + 30 热，或保留原 30 次口径

需要 Python 3.9+，仅用标准库。以下默认走 Rust mock、合成图像，不开真实桌面，不申请真实桌面锁。缺少 release 或身份字段会报错，不会搜索 PATH、自动切 debug 或退到其他后端。

```sh
# 单个新会话：首次 observe 是冷样本，后续 30 次是热样本，共 31 次。
python3 -B scripts/observe_benchmark.py --warm-samples 30
# 原口径保持不变：不传参数是 1 冷 + 29 热，共 30 次。
python3 -B scripts/observe_benchmark.py
# 重跑同一产物：把上次报告的 64 位 sha256 填入下面的变量。
python3 -B scripts/observe_benchmark.py --expect-sha256 "$EXPECTED_SHA256"
```

如需显式比较 debug，只用以下方式作**单独**的一组，别把这组当成 release 结果：

```sh
cargo build --bin kss-computer-use
python3 -B scripts/observe_benchmark.py --binary ./target/debug/kss-computer-use --allow-debug
python3 -B scripts/test_observe_benchmark.py
```

若要测真实桌面，先确认操作者同意采集，切换到无敏感信息的固定场景，且桌面未被其他任务占用。此时才可显式运行 `python3 -B scripts/observe_benchmark.py --desktop`。它要经过正常的单写者锁和权限检查，不隐式接管已有会话。脚本只开一个新会话，按指定口径串行 observe，再 close 和关闭 stdin；不会发送 step、点击、键盘或剪贴板动作。失败不重试，不向其他进程发信号。

### 3. 读数与边界

| 字段 | 意义 |
| --- | --- |
| `requested / completed` | 计划 / 实际验证通过的 observe 总次数；只有退出码为零且两者相等才是完整基线。 |
| `cold` / `warm` | 分组字段各自包含 `requested`、`completed`、`median_ms`、`p95_ms`。cold 是新会话首次 observe，不是主机进程启动延迟；其两个分位值均等于首轮耗时。warm 不含首轮；复测 1+30 时应确认 cold 1/1、warm 30/30，并引用 warm 的分位值。 |
| `first_ms` | open 后第一次 observe，包括 host 捕获、编码、stdio 传输、客户端 JSON 解析；不含启动、握手、open、close、客户端图像完整性校验、模型推理或画面渲染。 |
| `median_ms / p95_ms` | 所有有效样本**包含首轮**，单位毫秒。中位数取中间两数平均；p95 用 nearest rank，30 个样本取排序后第 29 个。无样本为 null。 |
| `backend / width_px / height_px` | 后端与实际回图尺寸。固定 primary，请求上限 1366×768；不同场景、分辨率、缩放与编码负载不可直接横比。 |
| `executable / sha256 / debug_assertions` | 本次启动的绝对路径、磁盘产物 SHA-256、实际断言开关。固定 digest 用于防止误测其他产物，不是签名验证。 |

**样本何时计数：**收到完整回包并解析 JSON 后即停止计时，再严格解码 base64、检查 PNG 签名、chunk 边界与 CRC、首个 IHDR、连续 IDAT 和末尾 IEND。IHDR 尺寸必须等于本轮元数据；脚本按该尺寸限制 zlib 解压量，检查扫描行长度和滤波标识，不重建或渲染像素。此检查针对主机输出的非隔行 PNG，不是通用 PNG 解码器。任一检查失败即停止采样并返回非零退出码；`completed` 和延迟分位数只含此前通过校验的样本。

**隐私边界：**完整 MCP 回包只在内存中短暂存在。基准既不打印也不落盘 PNG、base64、原始工具 JSON、屏幕文字或主机 stderr；只输出一行统计 JSON。报告含本机二进制路径，分享给他人时可删掉 `executable`。若需保存报告，可重定向**基准脚本**的 stdout，不要直接录制 MCP host stdout。默认 mock 的数字用于验证工具链，不能证明真实桌面的时延。
