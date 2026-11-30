# 通用截图热路径：release 对 release

这里测的是一项所有 macOS 主屏应用共用的能力：从调用 `computer_observe` 到收到一张新图。成功 `computer_step` 的末图也经过相同的观察实现。没有识别窗口标题、网站、账户或屏幕内容并选择特殊分支，也不缓存上一帧代替截图。

| 路径 | 处理方式 |
|---|---|
| 之前的 macOS 主屏 | 系统抓 RGBA → 编码全尺寸 PNG → 解码核验 → 大图再次解码后缩放 → 编码目标 PNG → 再解码核验 |
| 现在的 macOS 主屏 | 同一系统接口抓 RGBA → 按原有尺寸算法和 Triangle 滤镜缩放（尺寸已合适则不缩放）→ 编码一次目标 PNG |
| 只提供 PNG 的后端 | 仍对输入真正解码并执行尺寸限制；若需要缩小，复用刚解出的像素。已带显示映射的 provider 仍走它自己的映射与 PNG 校验路径。 |

输出是标准 PNG，不是 JPEG 或像素差分；观察 ID、过时依据拒绝、输入等待、屏幕录制权限及主屏范围不变。此优化不减少模型轮数，不改变模型输入分辨率，也不把其他系统的多显示器实现算作 macOS 的收益。

## 同一台 Mac 的真实应用：看一次新图快多少？

测量当前 Harness 调用一次 `computer_observe` 到收齐图像的墙钟，不计模型思考或计时外的窗口复核。表中单位均为 ms；每个版本、每个应用各取一次会话首帧，另取 20 张连续热帧。原主屏 1920×1080，返回 1365×768 PNG。

| 真实应用 | 热态中位数（旧 → 新） | 热态耗时减少 | 热态 P95（旧 → 新） | 会话首帧（旧 → 新，各 1 次） |
|---|---:|---:|---:|---:|
| 文本编辑（TextEdit） | 208.3 → 134.1 | 36% | 约 218 → 158.4 | 216.0 → 272.6 |
| 预览（Preview） | 255.9 → 147.7 | 42% | 303.3 → 166.7 | 274.3 → 197.6 |

两种应用每次热态看屏分别少约 **74 ms、108 ms**，不是完整任务快了 36–42%。TextEdit 的一次首帧反而更慢，不能承诺冷启动收益。两版都使用私有合成文档；每帧在计时外核对前台应用、窗口和合成颜色。Preview 的新旧颜色掩模相同；TextEdit 是同一文档与窗口，滚动位置已回顶，但跨版画面不声称逐像素相同。失焦、专用窗口消失或签名变化的轮次全部作废重开，不拼接热帧；因此表中不是实验全程的成功率或 P95 SLA。数据只覆盖这一台 Mac 的主屏。旧版先测预览，再测文本编辑，新版顺序反过来；系统后台负载未隔离。另做一次文本编辑跳到底部、回到顶部的动作核验：新版两个 step 的末图都可用（507 ms、451 ms），回顶后滚动和选择状态符合预期；仅作语义验证，不据此估算动作提速倍数。[四组逐帧样本、精度与剔除记录](benchmarks/generic-live.json)。

## 固定输入：像素已经拿到以后快多少？

| 合成输入（3 种内容） | 输出 | 旧版与新版 P50 的比值 |
|---|---|---:|
| 800×600，不缩放 | 800×600 | 3.25–3.74× |
| 1920×1080 | 1365×768 | 2.64–3.54× |
| 3024×1964 | 1183×768 | 4.12–6.83× |

例如同一张 1080p 表格，P50 从 **51.23 ms 降到 19.42 ms**。每版 9 组，每组 2 次预热、21 次计时；两版共 414 张输出都解码后与参考图逐像素对比，RGBA 四通道完全一致。这个倍率只适用于原始像素已在内存中到 Runtime 返回的区间，不是用户做完整任务的倍率。[九组完整数据](benchmarks/screenshot-fixture/README.md) · [旧版原始样本](benchmarks/screenshot-fixture/before-r1.json) · [新版原始样本](benchmarks/screenshot-fixture/after-r1.json) · [夹具与实验边界](../scripts/screenshot-fixture/README.md)。

## 对比制品

旧、新均为同一台机器上的优化构建，基础版本 `44de819`。实际桌面 MCP 可执行文件 SHA-256：旧 `47fd5a3b37a2b88fc74fca817bbfcb6eebeaf577ef3d68abde21d747005a979f`；新 `56f7b3cac2e04fffefaa87bbbfe38c310482628d867d93a3bd6a20cce113e5ef`。下面的内存夹具是另行编译的可执行文件，不能用它的摘要代替桌面进程的身份。

## 如何复测

- 先保存上一版发布产物和 SHA-256，再构建新版。同一台机器、同一主屏、同一窗口位置、相同的图像预算（1366×768）、两版都禁用 debug。将**会话首帧**与后续热帧分开；P95 使用 nearest-rank。
- 真实应用使用测试专用的合成内容。聚焦应用、移动窗口等准备在计时外。测量的是新鲜图像而不是只测点击是否成功；动作另用末图验证，不能把 `dispatched` 当作应用效果。真实桌面一次只运行一个采集者，不并发向鼠标键盘发指令。
- 使用下列命令比较真实本地 stdio MCP（不是模型往返）；不要保留桌面截图。仅在操作者同意时使用 `--desktop`。一次测试启动一个进程并在结束后释放会话。

~~~sh
python3 -B scripts/observe_benchmark.py --desktop --warm-samples 20 --binary "$OLD_RELEASE"
python3 -B scripts/observe_benchmark.py --desktop --warm-samples 20 --binary "$NEW_RELEASE"
~~~

这两条命令不准备应用、也不替你确认窗口是否在主屏。若当前 Harness 已持有桌面，不要同时起第二个采集者；改在 Harness 内调用 open / observe / close。真实桌面不保证相邻两次像素完全一致。

### 不需要操作桌面的同像素对照

下面从两份源码快照构建 **release** 夹具，分别调用各自版本的真实 `computer_observe` 实现。输入是相同的内存像素，不包含 OS 抓屏、MCP 序列化或模型耗时。三类合成内容覆盖小尺寸原样返回、1080p 缩小和 Retina 大图缩小。每张返回的 PNG 都在计时结束后解码，四个色彩通道、实际尺寸与参考输出必须完全相同，否则程序报错退出。

~~~sh
d=$(mktemp -d)
f=scripts/screenshot-fixture/run.py
python3 -B "$f" build --source 44de819 --arm png --bundle "$d/old"
python3 -B "$f" build --source working --arm raw --bundle "$d/new"
python3 -B "$f" measure --bundle "$d/old" --output "$d/old.json"
python3 -B "$f" measure --bundle "$d/new" --output "$d/new.json"
python3 -B "$f" compare "$d/old.json" "$d/new.json"
~~~
