# Linux/X11 功能对齐实施与验收计划

> 执行：subagent-driven，互不重叠模块并行；协调者集成审查与环境编排。用户已要求开始，无 worktree/commit/push。

**Goal:** Linux/X11 达到 Windows 已提供能力的等价语义，并修正审查缺陷，获得独立验收证据。
**Architecture:** 共用 Runtime/MCP/display-topology，在原生输入、显示、剪贴板、控制和反馈边界增加 Linux 适配；Docker 仅验证。
**Tech Stack:** Rust、X11/XTest/RandR、现有拓扑合成引擎、Claude CLI 独立验证。

## 执行规则
- 开发者先写回归测试，独立 CC 执行 RED；再实现并由 CC 执行 GREEN。编译检查可由开发者执行，不当验收证据。
- 同一轮共享文件只有一名 owner。各 worker 不 SSH、不启动 GUI、不发送真实输入；协调者统一安排独立 CC。
- 每项实现后独立 spec/code review，反馈退回原 worker；测试失败不扩大成功声明。

## 完整需求矩阵（所有条目都保留）
| ID | 交付 | 实现/证据状态 |
|---|---|---|
| D1 | root-pixel 坐标、HiDPI/分数缩放不误点 | root-pixel 真实 Xvfb 与 96/144/192 DPI 专项通过；不代表物理多屏/全部分数缩放已验收 |
| D2 | primary/id/desktop、多屏/变更、无 primary 回退 | 真实 Xvfb 逻辑多屏、primary/id/desktop、同 atom 变更、stale 拒绝及恢复通过；物理设备覆盖仍待验收 |
| D3 | 采集前预算与错误报告 | 真实 GetImage/decode 前预算拒绝测试通过；并非完整内存峰值/所有异常路径证明 |
| I1 | 原生 Unicode/键位规划与恢复 | 安全读取已有真实Xvfb bridge记录。A typed-target+B per-key journal独立源审查无阻断，实际15/6/5/16/7分组及完整191PASS+1ignored；不重复累计。D真实生产dispatch/release提取后16项实测4断言RED/12对照，设备绑定发送修复中；D360限定源码审查通过，独立16+3及全native210PASS/1ignored（10个旧C模型显式排除，分组不叠加）；XACE真实key-up仍HOLD。C原10模型失实已撤回，修正14模型获源码复审且实测4断言RED/10对照。新增writer边界17实测12指定断言RED/5对照；有限public checked/flags0/action-empty writer364已通过独立源码审查和实际map_wire16/partial2/xcb协议peer5、D16/3；map_backend17实际16PASS+唯一groups断言FAIL513。原组有重叠不累计，非真实X writer验收；groups/retirement仍未解决。完整残留归因与真实应用Unicode仍未完成；10月16日新增prevention366真实7项=2PASS/5指定FAIL，原17仍16PASS/groups531FAIL；10月19日共享preflight两文件实现冻结366并通过独立spec/quality源审；10月21日acer-win恢复后，独立CC/GLM已实际执行compile＋7/17/16/16/5/16/3，80个唯一测试全PASS、八份完整日志/远端本地hash主核，source/seed366不变且owned容器已清理；仅prevention有限门关闭，不等于恢复完整验收。groups责任退休设计+addendum及tests-only367新增7项已通过独立spec/quality源审；10月21日actual新7取得5指定line83断言FAIL/2正控PASS，完整raw/remote-localhash和ownedcleanup主核；collector因stdout/stderr交错误判qualification99，原证据保留，独立人工复核接受目标RED；三组旧回归已由独立CC仅补采7/17双skip/16=40uniquePASS/0FAIL，source/seed/ownedgone与payload/archivehash主核，不重跑RED；有限RED门关闭，非产品GREEN。两处remove生产修复GREEN1独立源审发现ownpreflight拒绝遗留Matched的P1；append-only新用例经CC实际476:18断言RED后，最小J失效Pending修正GREEN2通过独立复审，CC实际8+旧80=88uniquePASS/0FAIL，主核9完整raw/20payloadhash+archive与source367seed367/ownedgone；仅有限模型回归门关闭，source-copy/projection/XACE及真实应用Unicode/取消/live恢复验收仍未完成 |
| I2 | 明确 clipboard paste、所有权与资源清理 | 真实 Unicode/多行/重复粘贴断言通过；收尾曾出现 fixture 心跳停滞，单次诊断未复现，不算稳定性关闭 |
| I3 | 按键/拖拽/滚轮/hold 与取消清理实测 | 未完成 |
| C1 | X 桌面 writer 所有权及并发测试 | 真实 X11 lease 6 项（含1 helper）+5 protocol 通过；其余生命周期/端到端边界仍保留 |
| C2 | 环境识别一致/初始化期限/remote 恢复 | helper两项真实expiry回归已通过，原26+12+9+原生9仍通过；双ABI源码审查无新增阻断。foreground permit修复源审查通过，原真实admission1、新tracker6、正常8次acquire（1外层测试）及原回归均通过。creator3/witness/实际TIDreuse/消费者迁移仍未完成；raw publication391 A–D源码审查+8实际record/FD回归+x86最终ELF核验通过，creator3仍FAIL但均actualreaps1/资源未退；原permit/expiry回归仍PASS。noGO388实测FAIL、preprctl1PASS、真实TIDreuse未取得NOTQUALIFIED；fixture R1–R3 controls11实测7RED/4对照+delayed1RED；fixture-only396修复候选已审出跨cutoff负采样G1可假RED；397追加actualwait单项已独立执行目标assertionRED204（calls1，23us内false→true，210031us返回旧false，cutoff200000us），已授权最小fixture修复，尚未关闭资格门，也未修产品noGO；后续G1最小fixture398已独立13PASS、日志hash主核，仅fixture资格修正；10月19日对同398安排noGO/delayed-start/preprctl，scp/SSH在远端staging前因Host is down失败，三项均NOTRUN；原资格/产品缺口继续保留；noGO最小leaf设计已独立审查，C1 early-EOF有限分类范围已明确但未实现，C2等待后及时GO正控tests-only399已冻结并通过三目标compile-only，独立源审通过有限门且执行合同日志修正已落地，实跑未完成；均不属于已通过验收  10月21日最新：原398 RED与独立preprctl、原399 C2正控均已取得证据；新leaf+C1产品405经双ABI源码/编译审查后由CC实际compile＋81case全PASS/0FAIL，主核56双流原始日志、114payloadhash与source405seed403/ownedgone/postflightfetch0；两个earlyEOF阶段精确Timeout/126、普通127及signal9负例仍Protocol、等待后GO正控与noGO/delayed原预算均通过。仅该有限C1/noGO门关闭；creator/TID/消费者迁移、整体集成及完整C2仍未完成 |
| C3 | 全局急停热键 | 安全decoder51+57+3通过记录保留。真实canonical Stage1首个positive因映射有效性撤销而失败，0/116；Stage2真实停服disarm200533µs、refs1、恢复后四grabs消失/精确基线通过。两阶段owned cleanup确认。正向取消/negative replay仍未完成；一次不改行为的真实诊断确认首个失效为NewKeyboardNotify（device3/old3、changed0x3），不证明内容等价；有界重验证382已源码审查并实测新26=25FAIL/1PASS+aux8FAIL（与真实NKN历史分开）；N2追加4实际RED后完成394源码候选（40项及旧回归尚未执行）；源审发现prefetched FIFO额外press绕过candidate检查B1，398实际3项=2PASS/目标FAIL153且原40全PASS；最小400候选已独立源码审查，独立CC三项+40/旧51/57/指定socket3实际154个唯一测试全部PASS（主核原始日志）；仅B1源码/单元阻断关闭，未获live资格。不更改默认map或弱化撤销 |
| F1 | Linux 反馈 renderer 与截图排除 | 产品76原子请求修正已有独立4+117PASS和真实Linux ELF；focus fixture46修正已有独立13+27+13+Rust5=58PASS。10月16日唯一一次默认10case私有Xvfb GUI实际10PASS/rc0，全部focus guard在spawn之前、cleanup无错误，48PPM取回；主核证据archive和100个远端产物hash并查看4张预览（非全量视觉验收）。历史失败保留，正常renderer/observer复用已验证ELF而非新链接。capture exclusion仍unsupported/Host closed；无合成器修改授权，不由GUI通过推导真实截图排除或完整parity |
| Q1 | describe/schema/docs 对齐实际支持 | 未完成 |
| Q2 | Linux 独立单元/契约/真实 GUI/异常验收 | 未完成 |
| Q3 | TLS 端到端与隔离真实应用黑盒 | 未完成 |
| Q4 | Windows 构建/受影响回归、macOS 编译 | 未完成 |

## 当前证据索引（2026-10-16，未完成）
- 原生读取：`.agents/reports/2026-10-16-linux-native-keymap-read-green-1.md` 与 `2026-10-16-linux-native-target-safe-bridge-1.md`。后者保留首次runner参数错误（未启动X/测试）及修正后唯一实际live结果，不能称首次全绿。
- 凭据：`2026-10-16-linux-credentials-launcher-green-1.md` 与 `2026-10-16-linux-credentials-launcher-green-review.md`，测试通过不抵消源码审查缺口。
- 急停：`2026-10-16-linux-hotkey-qualified-runners-1.md`、`2026-10-16-linux-hotkey-wire-decoder-red-1.md`、`2026-10-16-linux-hotkey-wire-red-review.md`。旧Stage2精确abort调用点无backtrace，不认定已定位。
- 反馈：`2026-10-16-linux-renderer-process-eof-red-1.md`、`2026-10-16-linux-renderer-process-eof-green-1.md`、`2026-10-16-linux-renderer-eof-green-review.md`；链接、纯测试与真实UI/capture exclusion分开验收。
- 完整调度、冻结SHA和模型标签审计：`.agents/reports/2026-10-15-linux-parity-progress.md` 最新checkpoint及其引用的原始日志。除明确不变的测试/源码外，不把旧快照通过转移给新快照。

## 第一轮并行边界
### D — 显示 provider（实现 worker）
拥有 src/backend/linux.rs、src/backend/desktop.rs、src/backend/capture.rs、src/backend/mod.rs、新增 src/backend/linux_display/**、Cargo.toml/Cargo.lock（仅所需 Linux 依赖）。不改 dispatch、clipboard、native-input、mcp。
先加入物理几何、primary fallback、选择/预算/拓扑变化回归，通知协调者运行 RED。再接入实际 X11/RandR provider 与现有 DisplayProvider。编译命令：cargo check --locked --all-targets；Linux 编译另由测试侧执行。

### I — 原生文字（实现 worker）
拥有 crates/native-input/src/linux_x11.rs 及拆分子模块、crate 自身测试/manifest（如需依赖先请求，不抢 Cargo.lock）。不改根 backend/mcp。
先加入 Unicode/键位复原/非法文本/空 Wayland 环境单测，通知协调者运行 RED；再实现，避免长时间锁住 X server 或修改其他客户端输入状态。语义上 native 不隐式粘贴。

### 协调者（同时推进）
核实基线、建立本规格与矩阵，检查独立 CC 与 Linux 构建资源，明确后续 clipboard/lock/hotkey/feedback 接口与所有权，安排 RED/GREEN 和独立审查。不重复 worker 实现。

## 后续轮次（仍属完整目标）
- Clipboard：src/backend/dispatch.rs + linux_clipboard 模块 + native clipboard 专项测试。
- Control：src/mcp/lock.rs、worker 初始化、remote 失败分类；同 display 跨临时目录/不同 display/进程退出专项。
- Hotkey：src/mcp/hotkey.rs 的 Linux 适配和注册失败/释放/触发验证。
- Feedback：沿现有 renderer 协议增 Linux 平台，真实 screenshot exclusion + 用户可见交互验收。
- QA：独立 scripts/测试 fixture/README，最终矩阵逐项回填原始日志和结论，不能仅凭 worker 总结完成。

后续具体接口在前置检查后写入对应任务文件；未实施/未验证项不移出范围。

## October21 helper C1 initial qualified RED — current checkpoint

ActualCC69520 compile0/timelyGO1PASS/q0; real originalDc autonomousexpiry,
earlyEOF and return~399ms before originalDp reached exact Timeout assertion
331:9 (actualProtocol), target101/q0. Main read all6publicraw+JSON, checked
14payloadhashes/archivecc052ea5… and source403seed399/ownedgone/postflightfetch0.
This accepts initial before-read reproduction only. Bounded product E126/canonical
Processcausecache/trueEOF classifier+genuine127/signal controls authorized from
immutable403; source review/runtimeGREEN pending. Does not close keyboard I1,
helperfullGREEN, creator/TID/consumer, or any other unfinished matrix item.

## October21 helper product source readiness (not runtime acceptance)

Candidate405 SHA5a1e83f6… passed independent source/ABI review1 after realC1RED.
Dedicated expiry126, canonical Process cause cache and trueEOF classification
implemented; exact old Timeout/generic127 semantics preserved by source review.
Both ABI module codegen0 is not rootbuild/runtime. Planned CC81 gate still
requires final frozen wrappers, independent review and actual execution.
Next native clean source-copy recovery remains an implementation/provenance
contract gap, not merely missing a test run; accepted88 proves only its bounded
model slices. No current-union/full Linux or Windows parity claim is made.

## October21 C1/noGO actual finite GREEN accepted

CC27163 compile0/81casePASS/0FAIL/0ignored,27testinvocations+1compile; all
producer/qualification0 and boundedcleanup/source405seed403/postflightfetch0.
Main read56completepublicrawstreams and checked114payloadhashes/115archive
members (36bbef66…), actual91glm-5.3blocks/terminal0. Two C1 originalDp early
EOF targets now exactTimeout/kernel126; normal127/signal9 afterDc negative
controls retainProtocol, timelyGO and originalnoGO/startup/native/permit/IPC
regressions passed. Bounded405gate closed; does not provecurrentunionintegration,
fullhelper/creatorTID/consumer, fullnativekeyboardrecovery or overallLinuxparity.

## October21 native source-copy completion characterization

CC82204 actualcompile0, intended149:12 assertion101/q0,3distinct safety/source
controls each1PASS/q0, terminal0/resultsuccess63glm. Main fullraw/hash audit:
12payloads/13archive members2057c0fc…, source368seed367unchanged/ownedgone/
postflightfetch0. The desired clean-new-groups recovery still fails; this is not
a productfix or livephysicalswitch proof. Current-footprint B contract selected,
production coherent M map/controls/source qualification still missing; Unknown
preserved. Integrated430 source ready (405helper+full62native+rootlockedge),
actualhostbuild/appBMPreceipt/cancel/reuse not yet run. AdditionalARMcompile
finds2preexisting devices Cchar signedness errors146/231; ARM remains unaccepted.
All earlier unfinished full-matrix gates stay open. See focusedOct21plan.

### October21 integrated host actual build and first app setup failure

Actual union430 fresh locked/offline Linux computer-host rootbuild0,96.9s,
nonfresh artifactSHA952a29c8… . First app fixture setup99/FileNotFoundError/
zeroassertions, no host/input; not a productinput failure or app acceptance.
Collection-only continuation recovered original safe archive3ea125cf…; Main
allhash/raw audits in 2026-10-21-linux-native-app-input-1-execution.md.
Originalcleanup/collection/postflight0/ownedgone. Narrow NEW fixturev2 setup
repair pending, no test assertion rerun to mask collector interruption.
Source-copy conditionalRED remains unresolved; complete residualmatrix retained.

## 2026-10-21 最新真实应用 checkpoint（补充 I1/I3/C3，不关闭整项）

- 新source487只修native XIGetProperty未对齐serializer；独立产品/fixture审查后真实CC
  foreground执行4：freshrootbuild0、standalonenativecompile0、exact9marker回归9PASS/0FAIL。
  Main+独立证据审查核实raw/actualcompileridentity；不是全273native测试或整项GREEN。
- 同轮真实Tk已收到中文（4realkeyedges），不再是Device::serialize崩溃；但首短textRPC
  cancelled/dispatched/observationfailed，host随后退出，完整appFAIL。长文本pause/resume/
  reuse仍NOTRUN，未获得I3或C3live正负例资格。
- stderrqueuefull64与10实际请求矛盾；源码try_send.is_err混淆Disconnected，不能扩大队列/
  改Docker/关hotkey或放宽map安全。首次取消原因未动态记录，先最小只读终止状态诊断。
- Main核6exports/49payload/50members，archive4f1c4fcd…；remote99/cleanupcollectionpostflightfetch0，
  ownedgone，original:99未改。CLI读错nestedpath导致falseNOTRUN报告已被真实证据纠正。
- 源恢复projection/sourcecopy/XACE、完整Unicode/clipboard稳定性、hotkeylive、captureexclusion、
  Q1/TLS隔离blackbox/Windows/macOS/ARM残留不删除。详细报告native-app-input-4-execution.md
  与独立execution-4-evidence-review-1.md；原v1–v4FAIL保留。

## 2026-10-21 execution5 补充（I1/I3/C3 最新证据）

- source488仅增加stdio结束后的安全终止原因记录。CC实际freshrootbuild0，rootlib/native
  testcompile0，root4+native9共13项精确回归PASS；不是全693root/273native测试。
- 真实app依旧FAIL，中文已送达但短RPCcancelled/dispatched/observationfailed。已实际观察
  retainedfirstfailure=scratch_combined_notice，hotkey/shutdown两flag均true；具体通知mask/
  ranges/来源/绝对因果顺序未捕获，不能仅按code名宣布某numeric组合就是触发源。
- 长文本pause/resume/reuse NOTRUN；没有关闭I3/C3live或完整I1键盘恢复。没有放宽热键/
  keymap/coherence/队列/超时/容器权限，也没有用Docker配置替产品兜底。
- Main核6export57payload58members与全部raw/编译产物身份，独立evidence review
  880a8724…接受13PASS/diagnosticOBSERVED/appFAIL边界；archive20ebce58…，ownedgone/
  cleanupcollectionpostflightfetch0，原:99未改。A诊断3files已exact同步工作区并核hash，
  未commit/push。下一步仅证据驱动的最小修复设计，不猜放宽combined通知。
