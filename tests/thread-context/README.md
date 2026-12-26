# InitThread、消息泵与线程退出

在已测 x64 构建中，**InitThread(2) 要求 DUser 支持多线程，每条应用线程独占自己的 Context，同时共用 DUser 后台线程**。2 是一个模式值。尚未恢复微软内部枚举名。各模式含义来自分支、TLS 和显式加入实验，不能用按位或组合模式。它与 COM 的公寓模型分开设置。

## 模式与策略

| 低 16 位 | 首次初始化 | 第二条应用线程调用相同的 InitThread | 显式加入已有 Context |
|---|---|---|---|
| 0 | 沿用 DUser 当前线程安全策略，干净进程中有共享线程 | 干净进程中成功，Context 不同 | 本表未测 |
| 1 | 关闭线程安全，不启动共享线程 | 0x80040020 | 本表未测 |
| 2 | 要求线程安全，启动或复用共享线程 | 成功，Context 不同 | 双向拒绝 |
| 3 | 要求线程安全，启动或复用共享线程 | 成功，Context 不同 | 创建和加入都用 3 时可加入 |
| 4 | InitGadgets 拒绝，返回 0x80070057 | — | — |

- 先用 1 再释放，保持 DUser 加载且进程初始化仍有效。接着调用 0 仍无共享线程，2 和 3 都返回 0x80040020。DUser!ResourceManager::InitContextNL（0x22dae–0x22e14）读写 g_fThreadSafe。模式 1 会改变进程级策略，不宜在活跃的 UI 宿主里试切换。
- DirectUI 总是传入空的已有 Context。为区分 2 和 3，另起进程，让工作线程直接调用 DUser!InitGadgets，请求加入主线程的 Context。0x22e20 和 0x22f2a 拒绝模式 2 携带已有 Context，0x22fe0 拒绝加入由 2 创建的 Context。创建/请求为 2/2、2/3、3/2 均收到 0x80070057，3/3 返回同一指针。
- **显式加入的释放协议仍未解明。** 3/3 下工作线程调用 DeleteHandle 返回 0，DUser TLS 仍存在。主线程随后 UnInitThread 成功，但 s_cAppThreads 仍为 1，后台线程和消息泵回调仍在。此项只在单独的短命进程中观察，不据此推断普通 InitThread(3) 泄漏，也不额外猜测释放次数。

## 线程建立

以下 dui70 RVA 使用 10.0.26100.9278，DUser RVA 使用 10.0.26100.9949。两个模块各有一条 TLS 记录。

1. dui70!InitThread 在 0x43052 检查进程分配的 g_dwElSlot。0x43099 读取 TLS，已有记录时直接增加 +0x08 的计数。实测首次传 4 失败，但先成功再传 4 只会使计数从 1 变成 2，原 Context、线程对象和模式保持不变。
2. 首次调用分配并清零 0x1f0 字节，写入 TLS，创建 SBAlloc，初始化 FontCache 和 UIA 线程状态。+0x1c 保存配置，+0x58 可受 HKLM 下 Software\Microsoft\DirectUI\DynamicScaling 影响。基础配置为 Desktop（1），动态 DPI 感知可选 DesktopDynamic（4）。0x10000 选 Immersive（2）且走 ImmDisableLegacyIME，0x20000 选 Primary（3），0x40000 强制动态桌面候选。多个高位同时出现时配置选择优先级为 Primary、Immersive、DesktopDynamic。这里的配置编号与 DUser 模式分属不同字段。
3. 0x431bb–0x431ee 组装 tagINITGADGET，按偏移为 +0 大小 24、+4 低 16 位零扩展、+8 常量 3、+12 零、+16 空指针。DUser!InitGadgets 在 0x228fd 检查范围。+8 的 3 在 0x22e3a 触发 InitMPH，独立于 +4 的线程模式。首次模式 4 失败时 DirectUI 清除 TLS。
4. ResourceManager::InitSharedThread 在 0x2353b 经 _beginthreadex 创建 SharedThreadProc 并等待就绪。该线程有自己的 Thread 和 Context，创建 SharedEventProc 对应的 gadget，用 GetMessageExA / TranslateMessage / DispatchMessageA 驱动自己的循环。实测模式 2 下两条应用线程的 Thread、Context 和 DirectUI 记录分别不同，s_pthrSRT 相同。
5. DirectUI 记录首个指针与 DUser 的 g_tlsThread → Thread + 0x20c0 指向同一 Context。Context + 0x50 保存模式，+0x60 指向 CoreSC。共享线程的存在本身不能证明某项动画在这里逐帧运行。

## 消息如何抵达

应用线程的 dui70!StartMessagePump（0x72950）很短。它用 GetMessageW 取消息，非零时 TranslateMessage、DispatchMessageW，然后继续取。StopMessagePump（0xb0ef0）尾跳到 PostQuitMessage(0)，作用于调用线程。测试用 SetTimer 产生 WM_TIMER，回调在原线程调用 StopMessagePump。另一次直接投递 WM_QUIT(37)，循环同样返回 0。这里返回的是 GetMessageW 终止时的结果，不能用它取回 wParam。

DUser 在 USER32 取消息和等待时就能参与工作。以下路径由代码和匹配 PDB 确认，定时器测试验证 Win32 分发和回调表的安装与撤销，没有对每次内部调用计数。

- InitMPH（0x231d8）动态解析 RegisterMessagePumpHook。DUserInitHook（0x31eb0）保存原表，填入 MphProcessMessage、MphWaitMessageEx、MphGetQueueStatus 和 MphMsgWaitForMultipleObjectsEx。
- MphProcessMessage（0x23ae0）经 TLS 取得 Context 和 CoreSC。0x23b9f 进入 CoreSC::xwProcessNL，可调用 xwProcessMsgQNL、SafeMsgQ::xwProcessNL 和 Context::xwOnIdleNL。等待回调 0x23660 进入 CoreSC::DUIMsgWaitForMultipleObjectsEx。
- 一个生产者是 dui70!Element::_PostEvent（0x70ce0）。它将 gadget 和事件指针交给 DUserPostEvent。DUser 复制消息记录，0x17e78 处将条目压入队列，必要时 SetEvent 唤醒。这个路径与消息泵最后向 HWND 分发普通窗口消息可以并存。

## 退出顺序

UnInitThread 先检查进程槽和当前线程记录。进程有效但没有线程记录时返回 0x8004000a。0x439de 和 0x439ea 先调用 DUserFlushMessages 和 DUserFlushDeferredMessages，**之后**才递减计数。即使只解除一层嵌套初始化，也要考虑排队工作被执行的可能性。

- 计数仍大于零时立即成功返回。最后一次先 DeleteHandle 释放 DUser Context，再执行 UiaUninitThread。根据记录中的标记选择 BufferedPaintUnInit 和 CoUninitialize，随后清 FontCache。
- 继续处理可选的泄漏跟踪、颜色、GDI 对象、TransitionHandler 和样式表线程缓存，最后释放记录并在 0x43a99 清空 DirectUI TLS。宿主仍负责平衡自己成功执行的 COM 初始化。
- DUser 的线程销毁路径在 0x224e4 减少应用线程计数。共享线程退出路径可见 PostThreadMessageA(WM_QUIT) 和等待线程结束，UninitMPH 对应撤销消息泵集成。所有普通测试在最后一次 UnInitThread 后都观察到应用线程计数为零、s_pthrSRT 为空、g_mphReal 的原回调指针清空。之后才释放进程引用。

## 复验

使用 Windows x64 Python 3.11，脚本只依赖标准库。每个模式启动一个独立子进程，超时 15 秒。使用系统 DUser，校验固定文件 SHA-256 和实际模块路径。若系统 DLL 已更新，先重新审计偏移。不要仅替换哈希。

```powershell
python tests/thread-context/probe.py --dll .local/build/repro/dll-only/dui70.dll
python tests/thread-context/probe.py --dll .local/build/repro/dll-only/dui70.dll --sharing
```

省略 `--dll` 使用匹配的 System32 版本。两份 dui70 分别跑了八组普通和两组显式加入实验，配的是同一份 DUser。测试不接入通用 CI，也不修改公开绑定。

| 文件 | 标识 |
|---|---|
| dui70 10.0.26100.9278 | [固定 DLL 与 PDB](../../pinned/manifest.json)，g_dwElSlot = 0x181de4 |
| dui70 10.0.26100.10248 | bbc649a131309e29ad6886673df37824f8c9ebb15903a1a10ae0c833361eb24f，g_dwElSlot = 0x181de8 |
| DUser 10.0.26100.9949 | ed0ffc71966566e504733012435935788c236b4ac5e006a29899ae194840d327 |
| DUser.pdb | [微软符号文件](https://msdl.microsoft.com/download/symbols/DUser.pdb/9DE5CD75210D41C710A90AE7B765690C1/DUser.pdb)，SHA-256 为 41fd1d6bf843380ad813c29e40b4cf297f9bd8d3cddaef11acc442b96a6ea5a1 |
