# 一张图返回后，多久才发出基于它的动作？

这是客户端测量，不是截图计时。起点是客户端拿到包含一张新图的完整工具回包；终点是客户端即将调用基于该图的下一次 `computer_step`。两者之间可以是看图、模型生成、宿主调度、本地核验，甚至人为停顿。**这个数字既不是输入派发耗时，也不是模型推理耗时。**

## 接入已有客户端：不新增任何电脑操作

在一个电脑会话里创建一个 recorder，只包装原本就要发出的 observe 和 step。保留原返回值（含图）给原来的视觉和恢复逻辑；不要在计时器里安排新动作，也不要在循环里自动点击或重试。结束时只导出匿名事件，不保存图片、文本、坐标或原始请求/会话标识。起点只证明客户端拿到包含图像数据或附件引用的回包，不证明模型已看到该图，也不完整解码验证像素。open/close 仍由原客户端负责。同一 recorder 只支持一个会话内的串行调用；不要跨会话复用或并发调用，所有 observe/step 都要走它。若时钟回退或失效，合法工具调用仍正常转发，但仅保留失效前的记录；下一次独立采样应使用新的 recorder，不要跨两段配对。重复请求 ID 也隔断配对：客户端不能仅凭 ID 判断上次是否已在服务器登记，因此不会把这次回包当成新的计时依据。

~~~js
// 按客户端自己的模块加载方式导入。不要每轮重新创建 recorder。
import {createFrameGapRecorder} from './scripts/frame-gap/capture.mjs';
const r = createFrameGapRecorder();
// 第一轮，obsArgs 来自你本来的 observe 调用。
const frame = await r.observe(obsArgs, tools.mcp__computer__computer_observe);
// 在原有的下一次决策回合，确认这张图可用后，照常传入 based_on 等字段。
const result = await r.step(stepArgs, tools.mcp__computer__computer_step);
// 会话结束后供本地汇总；不要把 frame 或 result 加入导出文件。
const trace = r.exportTrace();
~~~

~~~sh
python3 -B scripts/frame-gap/report.py trace.json
# 仅验证工具协议与统计程序对接；始终使用 mock，不衡量真实决策时间。
node scripts/frame-gap/smoke-mock.mjs
~~~

## 怎样区分助手周期和未解释时间

可选：如果你有**同一会话、同一时基**的 DSH 助手周期，可另算其与每个合法间隔的重叠。导出器在本项目的 ASCII 工作区路径验证过，不支持的命名空间会拒绝导出；不要手动改路径绕过校验。选择本机专用会话和同窗端点，禁止跨会话拼接。不同源的单调时钟不能直接与 Unix 时间相减。若要关联 DSH 整毫秒记录，应在本次采样开始时私下保留整数 epoch 毫秒原点，使用相对于该原点的时间；发现回钟、时钟不一致或边界不齐，弃用该组归因。不要根据两端看起来接近而人工平移。默认 recorder 的单调时钟适用于单独算 gap，不要直接把它与另取的 epoch 拼起来。需要同窗归因时，在同一持久 Node 客户端按下面的方式**另建一次** recorder；最后一个事件后对照壁钟，若有明显跳变则只报 gap，不报覆盖：

~~~js
const originMs = Date.now(), tick0 = process.hrtime.bigint();
const relativeMs = () => Math.round(Number(process.hrtime.bigint() - tick0) / 1e6);
const r = createFrameGapRecorder({now: relativeMs});
// …按上文包装整个会话。结束时：
const trace = r.exportTrace();
// 有事件才可投影。originMs 用于 --start-ms，下面的值用于 --end-ms。
const endMs = trace.events.length ? originMs + trace.events.at(-1).at_ms : null;
~~~

~~~sh
python3 -B scripts/dsh_client_spans.py --session-file "$SESSION_FILE" --session-id "$SESSION_ID" \
  --start-ms "$ORIGIN_MS" --end-ms "$LAST_EVENT_EPOCH_MS" --relative-to-start > cycles.json
python3 -B scripts/frame-gap/report.py trace.json --cycles cycles.json
~~~

DSH 的周期来自一对真实的宿主事件，不是供应商 HTTP 或 GPU 起止。跨窗而缺端点的周期不参与；重叠是已观测完整周期给出的下界，某段为 0 也不排除它与未纳入的周期重叠。没有周期数据就报未观测，不把空缺理解成推理为零。上述输入即使通过格式校验，仍由采集者保证属于同一会话；文件本身刻意不包含真实身份。

## 真实样本：两个独立决策，不使用业务流程

在 macOS 的真实 release MCP 上，使用一个自有本地窗口，从第一页翻到末页，再返回第一页。两次动作各由独立助手回合决定；两次末图均核验了预期页态。没有自动重试或根据 OCR 框自动点击。宿主交付 960×540 PNG，但当前模型不能接收原生图片附件，故本地从每张 PNG 提取该夹具的匿名颜色布局再交给模型判断。**这是通过像素投影的诊断样本，不是对原生视觉模型或所有应用的跑分。** 真实采样以持久 REPL 在调用两端手工打点；可复用 recorder 另外用 release 的 mock stdio 端到端核验，不声称这个样本是由 recorder 自动生成。

| 间隔 | 回图 → 下一次 step 调用 | 与宿主助手周期重叠 | 未归因 | step 调用 → 下一张图 |
|---|---:|---:|---:|---:|
| 第一页 → 末页 | 8,267 ms | 7,922 ms | 345 ms | 439 ms |
| 末页 → 第一页 | 7,991 ms | 7,739 ms | 252 ms | 464 ms |

末帧没有后续动作，排除而不是算成 0。首帧到最终证据 17.161 秒（含两次决策），首次动作调用到最终证据 8.894 秒，均不含窗口准备和清理。两个间隔合计 16.258 秒，其中 15.661 秒与助手周期重叠；不能进一步将其拆成模型、宿主或网络，也不构成提速前后对照。统计的是调用发起，不保证宿主接受；报告中的过时指依据被其他帧替代，并不是 runtime 的时效认证。

用[匿名事件](benchmarks/frame-gap/events.json)和[同窗周期](benchmarks/frame-gap/spans.json)复算：

~~~sh
python3 -B scripts/frame-gap/report.py docs/benchmarks/frame-gap/events.json \
  --cycles docs/benchmarks/frame-gap/spans.json
~~~
