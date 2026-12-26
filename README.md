# DirectUI

延续 mingkuang 的工作，研究 Windows 的 DirectUI，并提供系统 `dui70.dll` 的 x64 C++ 绑定。[固定样本](pinned/manifest.json) 为 10.0.26100.9278。系统更新可能改变内部接口，使用前需核对目标版本。历史反射记录和 XML 样例保留在 [docs](docs/)。

[ABI 审阅记录](tools/dui-pipeline/ABI.md) · [工具目录](tools/README.md) · [消费者测试](tests/README.md)

**兼容性变化**　导入库仍按名称覆盖全部导出。公共头只声明有调用依据的 C 入口。静态数据通过 dllimport 引用，更新时请同时重新生成导入库并重编消费者。不要混用旧 lib 和新头文件。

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
