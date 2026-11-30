# frame-check：对当前 PNG 做一次本机文字核对

可选的宿主端小工具。与[性能基线](../../docs/computer-use-performance.md)一样用 macOS Vision 看像素；不同之处是直接读取宿主**已经拿到**的 `step` / `observe` 原 PNG 字节，不再采图、不落盘、不联网。它不是 MCP 工具，不会接管桌面、注入操作、选择文件或上传。**不要把 OCR 命中或框中心当作可点击目标**。身份、资料切换、窗口布局、确认对话框和发布入口仍须用同一张原图视觉核验；没认出也不能证明文字不存在。

## 宿主用法（同一回合）

需要 macOS 13+、具备简中和英文识别的系统 Vision、Apple Command Line Tools / Xcode。只在部署时编译一次，产物放在宿主自有私有目录，不改 Harness 包或 Rust 构建。不需要 Swift 包或第三方服务。

~~~sh
# 项目根目录运行。保留 build_dir 的值给同机宿主。
build_dir="$(mktemp -d)"
swiftc -O scripts/frame-check/main.swift -o "$build_dir/frame-check"
~~~

宿主预先决定少量明确的 UI 短语，在处理**当前工具返回**时把原始 PNG 与该次 observation ID 关联，再启动一次子进程。不要让模型为调用检查器单独多走一轮。如果宿主拿不到本次原 PNG，直接跳过，不得另行抓屏、翻旧图或从日志取图。示例仅演示宿主已持有 bytes 的情况：

~~~python
# checker 为上述二进制的绝对路径；png_bytes 是当前原图，不是 base64 文本。
import json, subprocess

try:
    p = subprocess.run([checker, "上传视频", "Upload video"], input=png_bytes,
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=3)
    hints = json.loads(p.stdout)["matches"] if p.returncode == 0 else None
except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
    hints = None
# 把 hints（或 None）和原图一并交给本轮审查；没有任何自动动作。
~~~

- 每项预期是一个独立 argv，不经 shell 插值。不从图中提取查询词，不传账号、凭据或个人数据（argv 在本机进程列表可见）。输入、原图和完整 OCR 结果不要写日志或转发到其他服务。
- 成功返回 0；stdout 一行 JSON，数组按参数顺序，`index` 从 0 开始。对象键顺序无意义。没有全文、候选词串或查询词回显。

~~~json
{"status":"ok","matches":[{"index":0,"matched":true,"ambiguous":false,"box":[682,504,161,45]},{"index":1,"matched":false,"ambiguous":false}]}
~~~

- 每条 Vision observation 只取首选候选，与**完整的一行**比较（Unicode 规范等价、全/半角及大小写折叠，连续空白合为一个空格并去掉首尾空白）。不跨行、不做包含、正则或模糊搜索；长句中出现短词、被拆行/并行、密集小字等情况都可能未命中。语言为 `zh-Hans`、`en-US`，准确模式，关闭语言纠错。
- 识别到同一预期行两处或更多：`matched:true, ambiguous:true`，不给框。唯一命中且框有效时，`box:[x,y,width,height]` 为原 PNG **左上原点**的像素半开矩形（不是 OS 点或设备坐标），由 Vision 的左下原点按 `y=(1-maxY)*height` 翻转、裁切并向外取整。唯一只表示“被 OCR 找到的一处”，不是视觉上唯一。未命中或框无效时无 `box`。
- 预期 1–16 个；每个最多 64 个 Swift Character、256 个 UTF-8 字节，不接受控制字符、空白项和归一化后重复项。分块读 stdin 到 EOF，最多 **16 MiB**。只处理单张正向静态 PNG；每边 ≤8192，像素总数 ≤16,777,216，最多 16,384 个块。校验块边界/CRC，去除文本、方向及配置文件等非像素元数据后用 ImageIO 解码，不旋转、缩放或裁剪原图。
- 可处理的错误为非零退出及固定 JSON，如 `{"status":"error","code":"invalid_png"}`。错误码：`invalid_expectations`、`input_limit`、`stdin_failed`、`invalid_png`、`unsupported_png`、`unsupported_platform`、`unsupported_language`、`ocr_failed`。无法启动、超时、非零退出、缺失/异常 JSON 均视为“检查不可用”，**不是未命中**，以原图为准。
- 字节/尺寸上限不是内存或耗时硬上限：系统 ImageIO/Vision 的分配、调度、模型加载、磁盘缓存和回收不受本工具控制，stdin 等 EOF 也可能阻塞。仅面向可信宿主的观测帧，不是通用不可信图片沙箱。由宿主设 deadline、关闭 stdin、终止并回收超时子进程（示例 3 秒仅示意），限制并发；不要因为超时重放操作。

## 复验

~~~sh
# 项目根目录；Python 3 标准库仅用于测试，非生产依赖
python3 -B scripts/frame-check/tests/test_frame_check.py -v
~~~

[合成夹具](tests/fixture.swift)通过 Core Graphics/Core Text 在内存绘出固定布局的 1000×600 PNG；[测试](tests/test_frame_check.py)编译真实检查器，经管道对接系统 Vision，断言简中、全角/大小写/空白、重复、缺失、拒绝子串、上下位置、无正文输出、输入界限及坏帧。无屏幕权限、无浏览器、无真实账号、无截图文件。不同系统版本的 OCR 有差异，这不是业务验收或端到端速度对比。
