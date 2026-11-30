# 本地性能计时（默认关闭）

给 **MCP host 子进程**同时设置以下两个环境变量，然后重启：

- `KSS_COMPUTER_USE_TIMING=1`（只有精确值 `1` 才开启）。
- `KSS_COMPUTER_USE_TIMING_FILE`：由你控制的本地目录内、**尚不存在**的文件绝对路径。目录须已存在；每个进程、每次重启使用新文件名。Unix 创建权限至多为 `0600`。

单独设置开关不再向 stderr 输出；不依赖 Cargo feature。文件已存在（包括符号链接、FIFO）或无法创建时，放弃计时，不覆盖、不追加、不回退到 stdout/stderr。stdout 仅传 JSON-RPC，stderr 留给宿主诊断。计时文件只包含固定阶段名、单调时钟耗时（微秒）和可选字节数，例如：

```text
[kss-timing] stage=scale duration_us=420 bytes=1874
```

| 阶段 | 计时边界 | bytes |
|---|---|---|
| `capture` | 后端采图；macOS 主屏取原始 RGBA，映射显示提供者在后端合成/缩放并返回 PNG | 原始像素字节或后端 PNG，取决于后端 |
| `scale` / `decode` | 单屏路径处理（原始 RGBA 的必要缩放与最终编码，或已有 PNG 的解码与必要缩放重编码） / 已映射 PNG 的解码校验；两者互斥 | 输出 PNG / 被校验 PNG |
| `inject` / `settle` | 整个输入阶段（含校验、动作自带的等待和必要清理） / 随后的实际稳定等待 | 无 |
| `stdio_queue` | 本地 stdio reader 入队到主循环取出；不含读取请求和 worker 执行时间 | 无 |
| `tool_encode` | 工具响应构造、base64、大小检查与 JSON 序列化 | 不含换行的帧 |
| `stdio_emit` | 已编码帧写入本地 stdout 并 flush；可能包括管道背压 | 帧及换行 |

不采集参数、正文、截图、动作类型、会话/请求/观察 ID 或绝对时间，不发送网络请求。不同请求不可按 ID 关联。独立线程负责打开文件和写入；生产端只尝试向 256 项有界队列投递，不等写盘。计时为尽力而为：队列已满、写入出错或退出时可能丢样，不等待最后一条写完。文件不自动轮转，采样结束后应关闭开关并自行清理文件。未执行或未成功返回的图像阶段不报大小。阶段之和不等于端到端时长：用户端模型规划/推理、客户端渲染和网络传输对 host 不可见。没有更改默认等待。

**无需真机的核验：** `cargo build --release --bin kss-computer-use` 后执行 `python3 -B tests/mock_timing.py`。脚本始终使用 `--mock-backend` 的合成图像与内存输入，检查开关、文件保护和阶段字段，并在不读取 stderr 的情况下发送 8192 个 ping，验证 EOF 后正常退出。`cargo test --lib watchdog_progress_while_stderr_locked` 将 mock 会话回拨至到期时间，确认即使 stderr 锁不可用，看门狗仍能取消并关闭会话。mock 延迟不代表真机性能。
