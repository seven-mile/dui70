# 验证与失败定位

从干净检出的仓库根目录运行。Windows 全量检查使用 VS 2022 x64 工具、Windows SDK、Python 3.11 和 PowerShell 7。工作流定义见 [pipeline.yml](../../.github/workflows/pipeline.yml)。

| 检查 | 命令 | 能发现的错误 |
|---|---|---|
| golden | `pwsh -File tools/dui-pipeline/ci.ps1 -GoldenOnly` | 输入散列变化、重建后多出或改变生成物 |
| abi | `pwsh -File tools/dui-pipeline/ci.ps1` | 结构、修饰名、头文件、已审槽位、接口或布局契约矛盾 |
| smoke | `pwsh -File tools/dui-pipeline/run.ps1` | 生成、链接、建窗或系统模块路径异常 |
| repro | `pwsh -File tools/dui-pipeline/repro.ps1` | 来源身份错误、导出或符号模型差异、派生证据无法重建 |

golden 可在 Linux 上运行。abi 在缺少缓存时获取经哈希校验的 DLL。smoke 还在独立步骤编译解决方案，使用 vcpkg 的 detours 和 wil。repro 需要 dumpbin、llvm-undname 和微软符号服务器。显式传入 `-Pdbutil` 或设置 `LLVM_PDBUTIL` 时，额外核对 LLVM 导出的公开符号名及重数。不可用时检查工具路径和下载日志。不要用 PATH 中的 MSVC undname 替代 LLVM 解码器。

## 独立检查

在 x64 Developer PowerShell 中先执行 repro 和 run.ps1，然后执行以下命令。

```powershell
python tools/dui-pipeline/verify_imports.py --dll .local/build/repro/dll-only/dui70.dll
python tools/dui-pipeline/verify_imports.py --lib .local/build/lib/dui70.lib
pwsh -File tests/childrenview/run.ps1 -RunNegative
```

第一条按固定 DLL 的可执行节区分代码与数据。第二条核对 x64 短导入记录的 DLL、名称、类别与链接器索引。第三条验证实际模块、导入数据地址、子元素计数和借用行为，并要求错误配置失败。系统建窗测试和固定 DLL 测试分别回答当前系统可否启动、指定样本是否满足契约。

## 如何读结果

- Symbols 比对目标类的修饰名，另行检查已公开的 C 名称。CDeclarations 核对审阅清单和部分同址证据。两者无法从 C 名称推断类型。
- Headers 包括独立消费者、错误 wchar_t 模式、未公开导出及可重现的头文件抽样。ProviderABI 检查 SDK 与生成的 UI Automation 接口能否共存。
- NameOrder 只比较名称首次出现的位置。重载和代码折叠会导致误判。报告保留差异，不能用它批准调用。
- ClassInfo、SlotIdentity 和 VTableLayout 检查手写接口、编译后重定位与多个基类子对象的槽位。已知矛盾、缺少必需输入和审计范围缩小会阻断。UNKNOWN 表示仍缺证据。
- 检查产物在 `.local/build/ci/`。先定位失败项，再看相关 JSON 或编译器输出。运行 `ci.ps1 -SelfTest` 可以单独验证检查器的错误路径。跳过检查的结果不等于全量通过。

[ABI 证据与限制](ABI.md) · [输入和生成契约](INTERFACE.md) · [测试目录](../../tests/README.md)
