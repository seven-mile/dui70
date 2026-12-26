# 从 86 个 C 导出恢复 x64 参数槽

样本为 Windows x64 的 dui70.dll 10.0.26100.9278 及匹配的公开 PDB。见[逐项结果和候选 C++ 签名](observations.md)与[输入及首轮预测摘要](baseline.json)。实验不参与绑定生成。

## 先看一个双方都漏掉的参数

三个版本的头文件都给 `InitProcessPriv` 声明了四个参数，首轮分析也只看到四个。复查时发现了第五个输入。下列地址都是此 DLL 的 RVA。

- 导出 0x81ff0 直接跳到 0x9720。三次 push 再减 0x30，栈指针比入口低 0x48。版本号为 14 的路径在 0x9792 执行 `cmp byte ptr [rsp+70h],0`，即入口 RSP + 0x28，恰为第五槽。非零时跳至 0x98e6，在 0x98f2 经 IAT 调用 GetCurrentPackageId。
- 内部调用方在 0x422b5 清零 R14D，0x423ff 将 R14B 写到 `[rsp+20h]`，0x4240e 设置 ECX 为 14，0x42413 调用 0x9720。计入返回地址后，两边位置相同。
- 现有 UITest 和 childrenview 只传了四个参数，无法保证该字节为零。这里能确认第五槽的低字节有用，仍不能确定源类型、业务命名或其它版本的契约。修订绑定前应按目标版本核查调用点。

## 首轮与事后对照

数字是**最高观察槽位与声明参数个数相等**的条目数。0 表示未观察到输入，计分时仍和零参匹配。未使用的尾参会漏报，临时寄存器残值会误报。这项指标不能等同于原型正确率。

| 方法 | 当前声明（13） | 旧头文件同名项（49） | 迁移中草案（86） |
|---|---:|---:|---:|
| 首轮，跟随直接跳转 | 11 | 43 | 53 |
| 首轮，再跟两层直接调用 | 12 | 38 | 48 |
| 事后，排除 LEA 对栈内容的读取 | 12 | 45 | 55 |
| 再计入第一个操作数的内存读，包括读改写 | 10 | 36 | 46 |
| 将上述新增观察限于只读操作数 | 11 | 45 | 55 |

三组有重叠，按名称匹配，不能相加。当前声明来自 eeb9c1b，其中部分也借助公开符号确认。旧头来自 eb8dc6a，可能对应不同版本。f6ba82a 的全覆盖草案只用于找分歧。例如 CreateDUIWrapper、CreateDUIWrapperEx、CreateDUIWrapperFromResource 的首轮观察为 2、3、5，和旧头一致，草案为 0、2、3。

### 哪些证据有用

- 机器码阶段仅用导出名区分修饰与非修饰入口，以序号记录结果。跟踪通用和浮点寄存器、栈偏移、保存及转发，单次分析最多处理 600 个状态。间接转移、预算耗尽等限制见 JSON 的 `limits`。DUI70_DUIXmlParserSetXMLFromResource 把 R9 保存到栈上，转交内层函数作为第五参。跟进调用后才能从 3 恢复到 4。
- 公开符号阶段只查入口及直接跳转链上的修饰函数名。30 项命中，6 项多义，另有 1 项涉及复杂签名。剩余 **23/86** 能解析出候选槽数，含成员函数接收者。23 项全部与跟进调用后的观察一致，但只覆盖当前声明的 4 项。DUI70_DUIXmlParserDestroy 同址有三个候选，包含不同类的 Destroy 和 HDelete，不能按第一个名字确定指针类型。
- 当前 13 个声明中，末次返回寄存器写入宽度在跟进调用前有 7 个吻合、6 个未知，跟进后 8 个吻合、5 个未知。IsAnimationsEnabled 各出口有 AL 写入和未知两种情况。DUI70_ElementStartDefer 的目标符号返回 void，机器码却留下 64 位寄存器写入。仅凭位宽无法确定返回类型。

### 为何会错

- RegisterCommonControls 调入 0x5144，0x5149 保存 R8。0x51b1 的 LEA 只取保存位置的地址，首轮却读出了第三槽的值。排除此类取址后，七个注册入口从 3 回到 0。
- DrawShadowTextEx 在 0xb0697 用 `cmp [rbp+97h],r12d` 读取入口 RSP + 0x58。首轮只看第二个操作数的栈读取，漏掉了第 11 槽和上文的第五槽。宽泛加入第一个操作数后，0x51b6 的 `and qword ptr [rsp+50h],0` 等清零操作又让九个注册入口误报。限制为只读可排除这些误报，也会漏掉真正依赖旧值的读改写。
- 最后一组对照与旧头仍有四处分歧。除 InitProcessPriv 外，StrToID 通过 IAT 尾跳 FindAtomW，UiaOnDestroySink 保留 RCX 后间接调用 RemovePropW，ElementFromGadget 将输入装进栈上结构传给间接调用。当前缺少导入函数摘要和跨指针的数据流，三者都报 0。
- 下一轮可以在另一个构建上先冻结规则，以调用方写入和被调方读取交叉验证。保留未知状态，分别评估槽数、宽度、指针用途及返回值。当前没有推断跨架构调用约定。

## 复验

需要完整 Git 历史、Python 3.11+ 和 PATH 中的 llvm-undname（实验用 LLVM 17.0.5）。在仓库根目录运行以下 PowerShell，先将匹配的 DLL 和 PDB 放在新的本地目录 `.local/replay`。输出文件必须不存在。

```powershell
$tool = "tools/export-analysis"
$d = ".local/replay"
python -m pip install -r "$tool/requirements.txt"
Copy-Item "$tool/scan.py","$tool/symbols.py","$tool/test_scan.py","tools/dui-pipeline/pdb_publics.py" $d
Push-Location $d
python test_scan.py
python scan.py dui70.dll code.json
python scan.py dui70.dll predictions.json --pdb DUI70.pdb
python scan.py dui70.dll lea.json --exclude-lea
python scan.py dui70.dll memory.json --memory-reads
python scan.py dui70.dll pure.json --pure-reads
Pop-Location
python "$tool/compare.py" "$d/dui70.dll" "$d/code.json" "$d/predictions.json" --lea "$d/lea.json" --memory "$d/memory.json" --pure "$d/pure.json" --table "$d/report.md"
git diff --no-index "$tool/observations.md" "$d/report.md"
```

首轮在单独目录运行，未向分析器提供头文件、人工清单或名称规则。这是输入隔离，研究者已接触过仓库。045074b 固定了首版脚本和两份完整输出的 SHA-256，之后才对照声明。新增对照开关改变了脚本摘要，所以复验按规范化 JSON 的 rows 摘要核对全部首轮观察，并检查 DLL、PDB 与符号读取脚本摘要。对照组有独立标签，不能替代首轮输入。
