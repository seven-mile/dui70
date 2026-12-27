# DirectUI

延续 mingkuang 的工作，研究 Windows 的 DirectUI，并提供系统 `dui70.dll` 的 x64 C++ 绑定。[固定样本](pinned/manifest.json) 为 10.0.26100.9278。系统更新可能改变内部接口，使用前需核对目标版本。历史反射记录和 XML 样例保留在 [docs](docs/)。

[ABI 审阅记录](tools/dui-pipeline/ABI.md) · [工具目录](tools/README.md) · [消费者测试](tests/README.md)

**兼容性变化**　导入库仍按名称覆盖全部导出。公共头只声明有调用依据的 C 入口。静态数据通过 dllimport 引用，更新时请同时重新生成导入库并重编消费者。不要混用旧 lib 和新头文件。

## 用 XML 创建窗口

在 VS 2022 x64 开发者命令行中运行下方的[运行时构建命令](#运行时会话)，把这个例子保存为 `main.cpp`，使用 `cl /std:c++20 /EHsc /MT /IDirectUI.Runtime\include main.cpp DirectUI.Runtime\x64\Release\DirectUI.Runtime.lib` 编译。使用默认 wchar_t，无需静态导入 dui70。

```cpp
#include <dui/authoring.h>
#include <cstdio>

int main() try {
    dui::application app;
    auto window = app.create_window({.title = L"DirectUI", .width = 300, .height = 180});
    window.load_xml(LR"xml(
        <duixml>
          <Element resid="Main" layout="borderlayout()" background="white">
            <Button id="atom(Confirm)" layoutpos="absolute" x="20" y="20"
                    width="200" height="52" active="mouse | keyboard"
                    content="Confirm" contentalign="middlecenter" background="rgb(192,220,244)" />
          </Element>
        </duixml>)xml", L"Main");

    auto confirm = window.find_button(L"Confirm");
    auto connection = confirm.on_click([w = window.ref()]() noexcept {
        w.request_close();
    });
    window.show();
    confirm.focus();
    return app.run();
} catch (const dui::error& e) {
    std::fprintf(stderr, "%s (0x%08lX)\n", e.what(), e.code());
    return 1;
}
```

- `application` 持有运行时会话和窗口登记表，必须在 UI 线程上最先创建、最后销毁。沿用下文的系统 DLL 检查。运行时失败抛出 `dui::error`，可通过 `code()` 读取 HRESULT。
- `window` 只可移动，析构时请求关闭。每个窗口只加载一棵 XML 树。加载过程中发生原生错误会请求关闭该窗口。`window_ref` 和 `button_ref` 可复制，不延长原生对象寿命。查找失败或类型不对会抛出异常。引用保留对象身份，`valid()` 同时检查窗口、监听器和树归属。
- 保留 `on_click` 返回的连接，析构或 `disconnect()` 即退订。同步回调须可复制且 `noexcept`。一次派发只遍历开始时的订阅范围，跳过已退订项。嵌套的 `invoke()` 会看到新加入的订阅。
- `request_close()` 与 WM_CLOSE 立即停止接受新操作，当前派发可以完成。实际销毁发生在 `run()` 的外层循环或应用退出清理时。嵌套消息循环即使处理 WM_CLOSE 也不能提前提交关闭。最后一个窗口关闭后循环退出。不要嵌套调用 `run()`，也不要直接销毁借用的 HWND。此保证仅适用于库管理的关闭路径。

## 运行时会话

需要在运行时选择启动 ABI 的 x64 应用可以单独构建 `DirectUI.Runtime`。在 VS 2022 的 x64 开发者命令行中执行下列命令。消费者使用 `/MT` 和默认的 `wchar_t`，无需生成导入库或下载 PDB。

```bat
msbuild DirectUI.Runtime\DirectUI.Runtime.vcxproj /p:Configuration=Release /p:Platform=x64
cl /std:c++20 /EHsc /MT /IDirectUI.Runtime\include tests\abi\session.cpp DirectUI.Runtime\x64\Release\DirectUI.Runtime.lib
```

```cpp
#include <dui/session.h>

HRESULT run() {
    dui::session ui;
    if (HRESULT hr = ui.open(); FAILED(hr)) return hr;
    // ui.module() 借出系统 HMODULE，可供独立验证过的动态绑定使用。
    return S_OK;
}
```

- 由 EXE 独占初始化，在同一个 UI 线程上打开和析构。会话进入 COM STA，初始化进程与线程并注册控件。先释放窗口、监听器和其他 DirectUI 对象，再让会话按逆序清理。跨线程析构会终止进程。
- 不要同时静态导入 dui70、提前加载系统模块或在多个 DLL 中分别链接会话实现。已有会话或已加载的系统模块返回 `HRESULT_FROM_WIN32(ERROR_ALREADY_INITIALIZED)`，不兼容的 COM apartment 返回 `RPC_E_CHANGED_MODE`。
- 默认按 [系统 DLL 的 SHA-256](DirectUI.Runtime/src/session.cpp) 选择启动契约，覆盖 6.1.7600.16385、10.0.26100.9278 和 10.0.26100.10248 三份样本。未登记的文件返回 `HRESULT_FROM_WIN32(ERROR_REVISION_MISMATCH)`。启动成功只覆盖初始化与清理，不能据此跨版本复用下面的固定类布局和虚表。

### 允许同族累积更新

需要跨累积更新运行 Button 应用时，显式使用 `dui::application app(dui::compatibility::compatible);`。底层等价入口为 `ui.open(dui::compatibility::compatible)`，保留 HRESULT。无参调用保持 `exact`。

两种模式都只从系统目录加载。Compatible 优先接受上述精确身份。仅当文件摘要未登记时，才按 DLL 固定版本资源的 10.0.19041 或 10.0.26100 选择 x64 候选，不看系统版本或显示字符串。Win7 仍需精确命中。

在调用任何 DirectUI 初始化函数之前，候选必须满足以下条件。

- 能绑定窗口、XML、元素、树和 Button 所需的全部动态导入。
- 两张导出的监听器虚表的六个槽位均指向对应方法。
- 初始化入口到第五参数读取的指令片段，以及元素挂接、移除、输入、事件四个分派点，匹配同一份[已审配置](DirectUI.Runtime/src/profiles.inc)。只检查虚表无法区分折叠成相同地址的空方法。

缺少必要导入返回 `ERROR_PROC_NOT_FOUND` 对应的 HRESULT，未知系列或证据不匹配返回 `ERROR_REVISION_MISMATCH` 对应的 HRESULT。重编译也可能造成保守拒绝。检查不覆盖被调用函数的全部行为、掩去的地址目标或任意类布局，且发生在系统加载器映射模块之后。它只用于降低 Button 路径的 ABI 风险，不能验证文件来源。配置生成及复核见[工具说明](tools/layout-analysis/README.md#runtime-profiles)。

### 按需绑定

在调用原始 ABI 的翻译单元中增加 `DirectUI/include` 和 `/Zc:wchar_t-`，链接同一份运行时库。无需链接 `dui70.lib`。应用的其他翻译单元可以继续使用默认 `wchar_t`。

```cpp
#include <dui/session.h>
#include <dui_imports.h>

HRESULT invoke(const dui::session& ui, DirectUI::Element* target) {
    dui::imports::button buttons;
    if (HRESULT hr = ui.bind(buttons); FAILED(hr)) return hr;
    return buttons.DefaultAction(target);
}
```

`ui.bind(hosts, parser, elements, buttons)` 可以一次绑定多个组。选择需要的 [host、xml、element、tree、button](DirectUI/include/dui_imports.h)，成功后在会话所属线程内使用。组内指针借用会话的模块，不能在会话析构后调用。任何一个导出缺失都返回 `HRESULT_FROM_WIN32(ERROR_PROC_NOT_FOUND)` 并清空本次请求的全部组。

参数中的对象必须存活且来自同一会话。实例调用以对象指针为第一参数。按钮的 `DefaultAction` 检查主虚表地址，只有确切的内置 Button 才调用其导出实现，子类返回 `E_NOINTERFACE`。此接口不提供通用虚分派。签名由 [生成器](tools/dui-pipeline/emit_imports.py) 从已选的模型记录生成，导出名匹配不能验证回调布局或未修饰 C 函数的签名。

### 订阅 Button 点击

持有当前会话创建的内置 Button 指针后，应用可以直接订阅点击。包含 `<dui/click_subscription.h>` 的翻译单元可以使用默认 `wchar_t`，无需接触监听器虚表或 `Event` 布局。

```cpp
#include <dui/click_subscription.h>

struct counter {
    int clicks = 0;
    dui::click_subscription connection;

    HRESULT watch(const dui::session& ui, DirectUI::Element* button) {
        return connection.connect(ui, button, [this]() noexcept { ++clicks; });
    }
};
```

订阅对象必须活到需要接收点击时，在会话结束前销毁。连接、查询、回调与析构都在会话线程上进行。仅接受确切的内置 Button，忽略其他元素冒泡的点击。可同时使用多个订阅对象，同一对象重复连接返回 `HRESULT_FROM_WIN32(ERROR_ALREADY_INITIALIZED)`。

回调须可复制且不抛异常。调用是同步的，可以在回调内 `disconnect()`，关闭窗口等销毁操作建议投递到消息循环。析构自动退订，重复退订无副作用。元素先分离时 `connected()` 变为 false，此时可以重新连接。订阅对象保留回调直到退订、替换或析构，捕获的引用应由调用者保证有效。构造回调及分配监听器时可能抛出 C++ 异常。

## 从旧工程迁移

1. 移除对旧 DirectUI 项目和 demangler 的引用。用 x64 Native Tools Command Prompt 执行下列命令生成导入库。
2. 将 `DirectUI/include` 加入包含路径，使用 `#include <DirectUI.h>`、C++20 和 `/Zc:wchar_t-`，链接生成的 `dui70.lib`。运行时由系统 DLL 提供实现。`DirectUI/src` 只用于校验符号，不能链接进应用。
3. 对照 [UITest](UITest/UITest.cpp) 迁移监听器，特别是 `IElementListener::OnListenedPropertyChanging`。保留 `override`，让编译器检查签名。此版本只验证 x64，已移除解决方案中的 Win32 配置。

```bat
lib.exe /def:DirectUI\dui70.def /machine:x64 /out:dui70.lib
```

## 运行 UITest

使用 VS 2022 的 MSVC v143、Windows SDK、PowerShell 7、Python 3.11 和 vcpkg。将 `VCPKG_ROOT` 指向 vcpkg 安装目录。在 x64 Developer PowerShell 中执行以下命令。

```powershell
vcpkg install detours:x64-windows wil:x64-windows
msbuild "DirectUI Library.sln" /p:Configuration=Debug /p:Platform=x64
pwsh -File tools/dui-pipeline/run.ps1
```

解决方案自行从 def 构建导入库。最后一条命令独立构建样例，短暂打开窗口，检查标题和系统 DLL 路径。无交互桌面可加 `-SkipRun`，此时只验证构建。

## 复核绑定

| 问题 | 从仓库根目录执行 |
|---|---|
| 固定输入能否重建已提交的生成文件 | `pwsh -File tools/dui-pipeline/ci.ps1 -GoldenOnly` |
| 声明、导出名与受审虚表是否一致 | `pwsh -File tools/dui-pipeline/ci.ps1` |
| 能否从微软符号服务器的 DLL 和 PDB 重建证据 | `pwsh -File tools/dui-pipeline/repro.ps1` |
| ChildrenView 是否在指定 DLL 上运行，错误样本能否被拒绝 | 先跑 repro，再执行 `pwsh -File tests/childrenview/run.ps1 -RunNegative` |

完整检查需要 Windows 工具链和固定 DLL，首次运行需要网络。repro 还需要 LLVM 的 llvm-pdbutil 和 llvm-undname。修改生成规则后运行 `python tools/dui-pipeline/regen.py` 并一同提交生成差异。

导出名一致只证明符号层面的匹配。ICF 折叠可能让多个函数共用地址，部分虚表槽位的身份仍未知。NameOrder 只报告按名称推断的偏差。查看 SlotIdentity、VTableLayout 的覆盖范围和 UNKNOWN 项后再决定能否调用具体接口。

[绑定目录](DirectUI/README.md) · [数据契约](tools/dui-pipeline/INTERFACE.md) · [检查细节](tools/dui-pipeline/CI.md)
