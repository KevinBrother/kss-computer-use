# 你是一个对标 ChatGPT 的 computer-use

## 现状与已知的问题

- 现在的你还不完善
- 多屏幕搞不定
- 速度极其的慢

## 要求

- 你要能子进化，我现在的思路是你一准备一些 computer-use 相关的测试案例，然后自己去测试，如果发现有问题，就自己去修复，直到测试通过为止。然后再去测试其他的案例，直到你觉得自己已经完善了。
- 要用 subagent 的方式，充分利用并发能力来快速的迭代

## 额外的最基础的测试功能

- 能正确并快速的 使用 `multipost-open-publishers` 这个技能

## 自主处理的规则

- 桌面锁冲突（`lease_conflict` / `CONNECTION_CLOSED`）一律自己处理，不要问用户：用 `ps -axo pid,ppid,etime,command | grep kss-computer` 找到占锁进程，直接 kill（包括其他 agent 平台如 Hermes 拉起的实例），然后验证。
- 不能直接连 MCP 时，用 Python 脚本经 stdio 直接跑 `target/release/kss-computer-use` 的 JSON-RPC 来测试（debug 仅用于显式对照实验），不要等用户重连。
- 只有 macOS 系统权限（辅助功能、屏幕录制）这类只有用户能点的设置，才需要请求用户协助；授权对象是实际宿主进程（后台会话为 `claude.exe`）。

## 桌面任务的低延迟约定

- 一个成功 step 返回了清晰、稳定的末图：在同一轮既核验刚才的结果，也从这张图定位下一目标。已有可用图时不要再 observe 一次，不为描述计划单开工具回合。
- 需要本地文字辅助时，对当前原图一次核验所有预期短语；OCR 不代替视觉确认身份或布局，不自动点击词框、不复用旧图坐标。图不清楚、目标不唯一、界面变化或结果不确定，停止快速路径，按工具恢复约定处理。
- 衡量工作流请同时记录“首次动作到最终证据”和“包含首轮决策的墙钟”；不要把调用工具之前写脚本或准备页面的时间算作零。见[实测方法与限制](docs/client-turn-latency.md)。

## 性能基线（macOS）

- MCP 必须指向 `target/release/kss-computer-use`（`cargo build --release --bin kss-computer-use`）。debug 构建单次 observe 约 7s，release 约 0.25s。改完代码后要重新 release 构建。
