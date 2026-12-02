# macOS：一次跨目标单击，按下、抬起和 click 分别落在哪儿？

**真机结论：旧 macOS release 跨按钮命中 2/16，修复候选同条件 16/16。** 这是单击落点准确性，不是耗时或通用成功率。每次点击同时核对按下、抬起和 click，两个方向各 8 次，不借用同点控制来抬高分母。

| 实际制品 | A→B | B→A | 同点阳性控制 |
|---|---:|---:|---:|
| [原生产 release](benchmarks/click-landing/baseline-r3.json)（49596a1a） | 1/8 | 1/8 | 2/2 |
| [隔离候选](benchmarks/click-landing/candidate.json)（cb5aba0d） | 8/8 | 8/8 | 2/2 |
| [标准 release 路径重新构建后的单独冒烟](benchmarks/click-landing/production-smoke.json)（f6483ddd） | 2/2 | 2/2 | 2/2 |

两轮均使用 macOS 主屏、本地隔离 Chrome 夹具和直接 stdio 的生产级 MCP；旧版先跑，候选后跑。标准路径实测制品已重新接回 DSH，describe 返回 macos/aarch64、debug_assertions=false。没有测其他 App 的命中率或端到端任务耗时。此前那一次 Reset 异常与本次故障表现一致，但无法从历史记录追认其唯一原因。

上轮[回图等待预检](benchmarks/settle/live-default.json#L1160-L1189)出现过一次反例：自有网页初始灰色，请求 Reset 后变绿。Reset 本身只会清除状态，只有 Start 的 click 会置绿。那次没记录发出的原生坐标、起始指针或三个事件的目标，不足以单凭它指认根因。先移动到 **目标** 才点击也不是这次的有效测试：即使按钮误用旧位置，仍有可能命中。

## 如何区分原因

- **夹具**：A 和 B 都是本地、无副作用的控件。跑 A→B 和 B→A。起点可以核验、指针可以预置到**出发侧**，但不能单独移动到要点击的目标后再计分。
- **操作**：读取当前夹具画面，核验前台及起点，对另一侧发一个真实单击；不发第二次单击纠正第一下。请求的图像坐标、预先测得的指针位置和结果归属各自记录，不把它们视为同一个量。
- **证据**：对比同一试次前后 A/B 各自可见的 down、up、click 计数。目标侧三项各增加 1，出发侧计数不动，且派发和观测均正常，才记“命中”。出发侧任何新增事件都单列；只派发、计数未变、末图不可用不算成功，也不假设该落在另一侧。
- **取舍**：两臂保持动作后 300 ms 和批次动作之间 100 ms；复现应看实际落点，不拿更长截图延时掩盖错点。单击夹具的命中率不等于所有 App、拖动或多屏的正确率。

## 原版证据与修复

[旧 release 正式逐次数据](benchmarks/click-landing/baseline-r3.json)：两个方向均只有 1/8 命中，合计 14/16 次按下、抬起和 click 都计在出发侧。相反，A→A 与 B→B 两个原地控制均正确。首个 A→B 例子的起始原生指针为 (114, 215)，按图尺寸换算目标约为 (498, 217)，操作后的系统指针确实在 (498, 217)，但三个事件全由 A 收到。**末图上光标停在目标不证明刚才的按钮事件也在目标。** [前台变化预检](benchmarks/click-landing/baseline.json)、[首帧缺少按钮的预检](benchmarks/click-landing/baseline-scored.json)都在鼠标移动前退出并释放，不计为成功或误点。

原实现先向 Quartz 投递 Move，随后在建立 down/up 两个事件时重新读取系统指针；在异步移动尚未反映到查询结果时，两者会带入旧坐标。修复改为给计划内的按钮边沿传递当次动作已经映射的坐标；双击的每对事件使用同一目标，拖动在起点按下、终点抬起。取消时的释放和无目标的自由按钮仍以当时的指针为准，不将光标拉到未到达的终点。不增加事件、sleep 或自动重试，也没有更改 MCP 请求格式。

复跑：[自有双按钮夹具与受控操作说明](../examples/acceptance/click-landing/README.md)。独立从匿名计数复算：

~~~sh
python3 -B -m unittest discover -s scripts/click-landing-report
python3 -B scripts/click-landing-report/report.py docs/benchmarks/click-landing/*.json
~~~
