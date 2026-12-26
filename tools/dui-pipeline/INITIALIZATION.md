# DirectUI 进程和线程初始化审计

## 第五个参数何时出现

最晚在 [Windows 10 1507，2015 年 7 月](https://learn.microsoft.com/en-us/windows/uwp/whats-new/windows-10-build-10240) 发布时，x86 与 x64 的 InitProcessPriv 都已接收五个参数。10240 的第五参已经控制同一条图标加载路径。[ExplorerPatcher 的独立声明](https://github.com/ExplorerPatcher/dui70/blob/main/DirectUI/DirectUI.h) 也将它标为 Windows 10 新增，命名为 fInitCommctl。尚未验证 Windows 8.1 及 Windows 10 预览版，不能据此指定首个引入它的内部构建。

取样依据为 [Winbindex](https://winbindex.m417z.com/?file=dui70.dll) 的 PE 索引。下列文件来自微软符号服务器。复查时同时核对固定文件版本、机器类型和 SHA-256。仅按符号服务器路径推断版本会混入其他修订版。

| 文件版本 | 机器 | 微软下载路径与 SHA-256 | 观察 |
|---|---|---|---|
| 10.0.10240.16384 | x86 | [49febe827067a77786bb1f158e41fb7b279e150296ff62224a60552bccee3d47](https://msdl.microsoft.com/download/symbols/dui70.dll/559F3BE0167000/dui70.dll) | 0x67600 包装器压入 [ebp+18h]，返回 ret 14h，清理五个 DWORD |
| 10.0.10240.16384 | x64 | [e3d77a48b4ee62c3fa7625068c1904afd059edfdd6a73d7bcf7c59f49c95f60a](https://msdl.microsoft.com/download/symbols/dui70.dll/559F39561b0000/dui70.dll) | 0x6a830 跳到 0x2cf48，五次 push 加 0x40 局部栈。0x2cf96 读取 [rsp+90h] 到 DL，即入口 RSP + 0x28。0x2d13a 测试 DL，0x2d164 调用 GetCurrentPackageId，0x2d171 调入 0x24bc4 解析 LoadIconWithScaleDown |
| 10.0.26100.9278 | x86 | [7b055cfa2b3524db3fbeb28365703fbce6bea571be508d0790ad83784f77a310](https://msdl.microsoft.com/download/symbols/dui70.dll/955E04DC168000/dui70.dll) | 0x49ac0 仍压入 [ebp+18h]，ret 14h |
| 10.0.26100.9278 | x64 | [仓库固定样本及 PDB](../../pinned/manifest.json) | 下文分析及自动测试 |

x86 样本只用于独立核查参数槽数量。仓库绑定仍限 x64。下文 RVA 均属于固定 x64 样本，C 参数名为根据行为给出的解释。

## 五个输入

```cpp
long WINAPI InitProcessPriv(int duiVersion, HMODULE module,
                            bool registerControls, bool enableUIAutomation,
                            bool initCommctl);
```

| 输入 | 机器码与符号证据 |
|---|---|
| ECX | 0x9741 与 14 比较，其他值在 0x98c8 返回 E_INVALIDARG。这里的 14 是 DirectUI 接口版本 |
| RDX | 0x973e 保存到 RSI，0x97a9 作为模块传给 CClassFactory::ModuleAddRef(HINSTANCE)，退出时由 0x9ac7 调用 ModuleRelease(HINSTANCE)。两个宿主均使用 nullptr，未测试非空模块 |
| R8B | 0x973b 保存到 BPL，0x97be 非零路径在 0x98d2 调用 RegisterAllControls。宿主显式延后至 InitThread 成功后注册 |
| R9B | 0x9738 保存到 DIL，首次初始化时 0x98a6 写入 g_fEnableUIAutomationProvider |
| 入口 RSP + 0x28 | 0x81ff0 跳入 InitProcessWorker。三次 push 后减 0x30，0x9792 读取 [rsp+70h] 的低字节。内部调用方在 0x422b5 清零 R14D，0x423ff 将 R14B 写入 [rsp+20h]，0x42413 调用 0x9720。返回地址解释了两边的 8 字节差距 |

三个开关采用 bool 表示观察到的低字节布尔语义。比较版本号不能推断原始有符号性，保留 int。旧四参调用在 x64 仍能链接，但第五槽内容不受保证，故要求调用者显式选择。

## initCommctl 的作用范围

1. 第五参为假时跳过本次加载尝试。为真时，0x98f2 查询 GetCurrentPackageId。只有返回 [APPMODEL_ERROR_NO_PACKAGE](https://learn.microsoft.com/en-us/windows/win32/debug/system-error-codes--12000-15999-)（0x3d54）才从 0x9909 调用 DirectUI::LoadCommctlExports。这一检查先于重复初始化的计数分支。
2. 若函数指针尚未缓存，0x88c4 通过 IsolationAwareLoadLibraryW 加载 comctl32.dll，0x88e6 查找 LoadIconWithScaleDown。找不到导出就释放刚取得的模块。此辅助函数返回 void，初始化成功本身无法证明图标路径已经启用。
3. DirectUI::Value::ReloadIcon 在 0x53e54 读取缓存。指针为空时走 0x53fb2 分支，在 0x53fd9 调用 LoadImageW。指针有效时经 0x53e7b 间接调用该函数。[微软的图标说明](https://learn.microsoft.com/en-us/windows/win32/menurc/about-icons) 解释了从较大尺寸图像向下缩放的用途。这里没有检测像素差异。
4. UnInitProcessWorker 在 0x9ad2 减少引用计数，仍有引用时跳过清理。UnloadCommctlExports 在 0x87430 清函数指针，释放模块引用并清句柄。缓存为空不意味着整个进程都未加载 comctl32。

## 复验与生命周期

运行 [ChildrenView 测试](../../tests/childrenview/README.md)。在确认加载了固定 DLL 后，两个独立的无包身份进程先以版本 13 验证拒绝路径，再以版本 14 各初始化两次。测试直接读取缓存的函数指针（0x183648）与模块句柄（0x183650），并用 GetProcAddress 核实目标。

| 第五参顺序 | 第一次初始化后 | 第二次初始化后 | 释放一次 | 全部释放 |
|---|---|---|---|---|
| false → true | 空 | 已解析 | 已解析 | 空 |
| true → false | 已解析 | 已解析 | 已解析 | 空 |

两种顺序都表明 false 只跳过本次尝试。已测试无包身份进程，有包身份分支仅由控制流推断。

宿主以 (14, nullptr, false, true, true) 调用，选择启用可用的图标缩放路径，再执行 InitThread(2) 和 RegisterAllControls。0x43059 保存线程标志，0x8c60 起的注册序列逐项检查返回值符号位，成功返回零。退出时在同一线程上先 UnInitThread，再 UnInitProcessPriv，最后平衡成功的 COM 初始化。x86 对照中 InitThread 与 UnInitProcessPriv 均 ret 4，UnInitThread 与 RegisterAllControls 均直接 ret。线程标志各位含义和所有错误路径尚未逐一恢复。
