# macOS：按下发生在目标框，文字就一定跟过去吗？

本轮只测跨字段输入的正确性。使用包含[点击落点修复](macos-click-landing.md)的同一个 release。与[此前的模型操作对照](macos-click-text.md)分开：本轮的夹具读数不是模型思考时间，操作耗时不能用于推算 ChatGPT、Claude 或完整业务流程的提速。

**结论：当前没有正式真机成绩。** 正式计划含 Chrome / AppKit 各 8 个正常试次和 1 个拒焦对照；均未执行，不能报跨字段正确率、性能变化或建议开放生产批次。[第 5 次尝试](benchmarks/focus-after-click/chrome-preflight-5.json)使用修正后的判读器，但主屏自然唤醒后有近期 HID 活动；在创建测试宿主、打开夹具或截图之前停止，因此没有重试第二个应用。之前各批也未向桌面注入任何输入。生产配置按原始字节恢复。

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
