# macOS：按下发生在目标框，文字就一定跟过去吗？

本轮只测跨字段输入的正确性。使用包含[点击落点修复](macos-click-landing.md)的同一个 release。与[此前的模型操作对照](macos-click-text.md)分开：本轮的夹具读数不是模型思考时间，操作耗时不能用于推算 ChatGPT、Claude 或完整业务流程的提速。

**正常可聚焦的自有测试框中，AppKit 与 Chrome 各自的两次单步和一次批次都成功 4/4；两个故意拒焦的单步对照均停在点击，没有发文字。** 另保留 Chrome 较早的 1 次点击末图无法确认：未发送文字，不计成功。批次只验证末图，不能由此推断它能阻止输入到错误字段，生产仍不开启该配方。

## 采集边界

操作者是确定性的夹具读帧程序，不是视觉模型。Chrome 使用临时独立 profile，AppKit 使用本次启动的独立进程。每次调用前后检查前台进程、窗口标识、尺寸与遮挡；MCP 仍返回主屏图，仅在内存裁到夹具区域，再读取状态色块和挑战词。每轮随机词可在临时测试 URL/进程环境中出现，但不保存进公开报告。TARGET 的 `target_down` 是本轮实际左键按下的布尔锁存；**不是**事件次数、up/click 完成或焦点已交接的证据。整个夹具区域必须唯一匹配一套预先计算的配色（sRGB、Display P3，或下文指定的主屏 ICC）；不拼接来自不同模板的证据，多套同时可解则拒绝，不能根据某个像素猜下一步。所有动作均不按回车、不提交。

## 验收规则

- 每轮从新挑战开始：两个字段都空，**键盘焦点和鼠标指针都在左侧 GUARD**。不先移到右侧 TARGET；仅有“初次聚焦”不足以证明指针也在初始侧。
- A（两次单步）：第一次只点 TARGET。已返回图须证明目标收到了本次按下且当前持焦，确认后才可以发正文。不明确则停，不改成重试。
- B（实验动作批次）：同一起点，只发一次“左键点击 → 原生单行文本”。只有动作后的末图，没有对中间焦点的确认。B 仅在专属子进程显式启用，不能用于真实表单、敏感字段或提交。
- 正例需要同时看到：TARGET 收到操作、获得焦点、首个编辑符合本轮挑战、全词最终完全匹配，GUARD 全程没有编辑。不能用指针位置、前台 PID、字符数或 `dispatched` 代替这些证据。起点无效、中途丢图和已派发但效果未知均不算通过。
- 拒焦反例只走 A：有意让 TARGET 接到按下却不拿焦点；只有目标按下得到独立确认、焦点仍是 GUARD、两个字段仍空、操作者**没有发送文本请求**，才记一次正确阻止。不运行 B，不能解读为批次会自行阻止误输。

## 已保留的预检中止

首次预检没有发出任何输入。初版被夹具上方的窗口拦住；AppKit 记录到的 23×22 窗口层级等于系统光标层。修正检查后只豁免同时满足系统进程路径、专用光标层、小尺寸和热点一致的窗口，不放行任意遮挡。第二次 Chrome 的窗口不在主屏，AppKit 取到一张图但只识别出左侧 GUARD 色块，不能因此认定两个输入框都可见。两次均无正式点击或文本；[首批未尝试清单](benchmarks/focus-after-click/formal-not-attempted.json) 不计入成功率。后续重新安排的窗口与运行使用新文件，不覆盖这些记录。浏览器改用主屏中央的独立应用窗口，AppKit 按主屏编号取可见范围并居中；守卫拒绝部分落在副屏的窗口。另在无头 Chrome 验证：旧页面左右标签换行差一行，在 1000 / 1280 / 1440 px 宽度下两标记都相差 25 px；统一标签高度后这三个宽度的纵向差均为零。这是夹具修正，不是 CUA 本身的性能提升。

第三批两应用的窗口均完整位于主屏。Chrome 和 AppKit 都识别出左标记，固定模板右侧诊断点的 5×5 像素均为 RGB(28,158,173)，回图均无内嵌 ICC；但两套预声明模板均不能验证 TARGET 色块。这个诊断读数不证明目标，也未被用于输入。独立读取 CG 主屏 ICC（524 字节，SHA-256 `719166eee047bbb8b6a834984aaa6e254ecaba8dc2575d9f2951ede1b560e76b`），转换原设计的六个色块，预测的 TARGET 同样为 RGB(28,158,173)。因此下一次可使用独立计算的整套模板，而不是用失败图拟合阈值。两边各取一张图后停止并释放会话，拒焦与正式组未启动。[Chrome 第三次预检](benchmarks/focus-after-click/chrome-preflight-3.json) · [AppKit 第三次预检](benchmarks/focus-after-click/appkit-preflight-3.json)。

第四次只读预检中，两个应用都识别出 GUARD、TARGET 和状态行起点，但状态位未通过校验（`ambiguous_status_patch`）。[Chrome](benchmarks/focus-after-click/chrome-preflight-4.json) 和 [AppKit](benchmarks/focus-after-click/appkit-preflight-4.json) 分别只取一张图（300.874 / 276.039 ms）并释放会话；无移动、点击或文字。离线保持标记中心不动，仅将色块各向内收缩 1 像素，即可用该版判读器复现错误：用 16 像素宽的色块估算 18 像素的名义宽度，会把第 11 格的取样点向左推约 29 像素。这是测试读图问题，不是焦点失败。恢复生产配置后，系统报告活动显示器数为 0、主屏已睡眠；未唤醒主屏或修改电源策略。

新版判读器以两侧标记的中心距（Chrome 428、AppKit 440 个布局单位）计算横向比例，橙格只定位起点，再逐个校验 11 格的形状和颜色；不靠搜寻某个“真”位来修正偏移。离线覆盖两个夹具、四组栅格量化样本；缺格、错距、格融合和仅剩 5×5 中心的假格均须拒绝。22 项离线测试通过。此改动只在测试程序里，不改变 CUA 输入、等待或生产权限。

用户明确让出主屏后，[第 6 次 AppKit 预检](benchmarks/focus-after-click/appkit-preflight-6.json)在正常、拒焦两种模式均读全 11 位状态并核对了随机词；[Chrome 预检](benchmarks/focus-after-click/chrome-preflight-6.json)也读全 11 位，但无法唯一确认挑战词标签（`challenge_label_shape`）。两应用均只观察、不输入；AppKit 的两次预检不是两个正式成功样本。

在相同的离线 Chrome 页面（1152×720）复现标签故障：随机词背景本身大小正确，但 GUARD 聚焦轮廓有 6 个抗锯齿像素落入同一黄色容差。旧方法把两处合成一个包围盒，宽高比 1.81、填充率约 15%，所以拒绝。按主屏 ICC 离线转换后也复现。Chrome 判读改为只在夹具源码给定的标签区域检查唯一、完整的矩形；不放宽色差、不改 AppKit。25 项离线测试通过。

第 7 批两应用各两模式的四项预检都通过。[AppKit 正式组](benchmarks/focus-after-click/appkit-formal-7.json)在两臂均完整匹配，守卫框从未修改；其拒焦对照确实收到目标按下，焦点仍在旧框，程序未请求正文。[Chrome 首个正式组](benchmarks/focus-after-click/chrome-formal-7.json)在已核验的有效起点完成一次移动和一次点击，但点击末图的橙色状态锚形状未通过验证（`anchor_shape`）；未请求文字，不能判定实际焦点落在哪里。其余 8 行未尝试，所有中止记录保留。

第 8 批只重跑 Chrome：[两模式预检](benchmarks/focus-after-click/chrome-preflight-8.json)通过后，[正式组](benchmarks/focus-after-click/chrome-formal-8.json)的分步 4/4、批次 4/4，首次编辑正确、目标全词匹配且旧框未修改；拒焦的分步对照未发文字。第七批那次已派发但末图不明的点击仍单独计入历史，未被复跑替换。

| 夹具 | 分步（点击、核对焦点、输入） | 批次（点击＋输入，核对末图） | 中位耗时下降 |
|---|---:|---:|---:|
| AppKit | 1,383 ms | 760 ms | 45% |
| Chrome | 1,371 ms | 804 ms | 41% |

上表取两组完整对照，每格 4 次，从起点帧校验结束（`before.verified_ms`）到末图校验结束。包括动作、回图和夹具判读，不含模型推理或页面准备；不是业务提速。结束后生产配置按原始字节恢复，宿主报告 macOS/aarch64 release，能力仅 `keyboard`。

浏览器判读器另经独立对照：将同一自有页面 1152×720 的图先转换颜色配置再重采样至 1094×684，目标框的红边与金色焦点环会混出极少量近橙色像素，旧版全图橙锚匹配在三种色彩配置的点击后与输词后共 6/6 被拒。分别只取消金边或替换红边都能消除该反例。新版只在由双标间距和状态行布局推导的区域找唯一完整锚，不放宽颜色或 11 位状态约束，同组 9/9 通过。这验证离线机制，未存第七批原图，不能追认是现场的唯一原因。

## 复跑

离线复核（不启动桌面、不注入输入）：

~~~sh
python3 -B -m unittest discover -s scripts/focus-after-click
python3 -B scripts/focus-after-click/verdict.py docs/benchmarks/focus-after-click/*.json
~~~

如需重新采样，仅在无人使用的、已解锁的 macOS 主屏，使用审核过的相同 release 和夹具。需要 Google Chrome、Swift 编译器、Tesseract（英文）以及带 Pillow、NumPy 的 Python。脚本默认拒绝未显式 `--live` 的运行，要求两个夹具的 SHA-256，且不覆盖旧证据。先跑只读预检；四个组合（两应用各正常／拒焦）均读对后，才能去掉 `--preflight` 并换新输出文件跑正式组。不要关闭用户的应用来腾出屏幕或解除遮挡。

~~~sh
python3 -B scripts/focus-after-click/live.py --live --preflight --app both \
  --html-sha ba0d214f5663247268ccf13850b4bcb5d57d3a3ee3fa1e60ab108132f7a9c431 \
  --swift-sha 6ec1afb77ccb3c1fcc6d4a46dd90e8c25512b793b8529dcb88ca839327c5298a \
  --output docs/benchmarks/focus-after-click/local-preflight.json
~~~

[夹具和复跑要求](../examples/acceptance/click-text/README.md) · [之前的单击落点实测](macos-click-landing.md)。
