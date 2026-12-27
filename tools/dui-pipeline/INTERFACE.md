# DirectUI 绑定的数据契约

## 从系统文件到头文件

```text
DLL + PDB → extract.py → 导出表与临时符号记录 → model.py → 符号模型
DLL + 符号模型 → 虚表、基类子对象与数组布局分析 → 固定证据
固定证据 + 人工契约 → regen.py → 头文件、验证桩和导入库定义
```

刷新样本需要 Windows 工具链。重建已提交的代码只需要 Python。两者分别由 [repro 与 golden](CI.md) 验证。

## 1. 固定输入

[pinned/](../../pinned/) 仅保存机器输入。其余说明放在本页。每个文件的 LF 规范化散列记录在 [pinned.sha256](pinned.sha256)。散列可以发现改动，无法证明人工假设正确。

| 输入 | 来源 | 用途 |
|---|---|---|
| manifest.json | 样本来源和身份 | 限定架构、哈希、PE 与 PDB 身份 |
| exports.json | DLL 导出表 | 固定名称、序号与 RVA |
| symbols.json | 导出与 PDB publics 的联合模型 | 修饰名、成员归属和导出类型 |
| class-names.txt | 历史类名普查，每行一个名称 | 在没有构造函数、析构函数或虚表符号时辅助分类 |
| classes.json | 人工选择的类和继承关系 | 限定生成范围，不能从头文件反推覆盖率 |
| vtable-slots.json | DLL 与符号模型 | 槽位顺序、目标与同址候选 |
| mi-interface-lengths.json | 人工提供的接口长度 | 表尾无法独立确定时提供边界，不能覆盖更长的实测前缀 |
| mi-tables.json | DLL、符号与人工长度 | 多继承子对象表、长度依据和构造函数引用 |
| dynarray-contracts.json | 从固定样本推导的布局与排除记录 | 限定 ChildrenView 等视图可使用的偏移 |

类名清单影响分类，生成范围由 classes.json 单独控制。重建符号时必须提供相同的类名清单。添加类时同步审阅继承关系、虚表证据、生成头与消费者测试。
### 1.1 manifest.json

以 [manifest.json](../../pinned/manifest.json) 中的哈希和符号服务器 URL 为准。系统目录返回的维护版本可能与文件的 FixedFileInfo 不同。下载后先验证完整文件，再用 PE 导出的时间戳、映像大小和 RSDS 记录核对来源。PDB 的索引由去掉连字符的 GUID 和不补零的十六进制 RSDS Age 构成。

#### 公开符号地址

- MSF 7 输入使用 PDB Info 的 GUID 和 DBI 的 Age 匹配 PE 的 RSDS。Info Age 单独记录，不能代替 DBI Age。即使传入 `--new-pin` 也必须匹配。
- 无 OMAP 时按 PE 节表换算地址。有 OMAP 时先用原始节表求源 RVA，再通过 OMAP_FROM_SRC 的有序区间映射到最终映像。只有反向表或缺原始节表时拒绝推断。
- S_PUB32 的记录偏移不参与地址计算。已删除区间和无有效节的记录保留名字，地址为 null。不同名字可以共址。当前 dui70 的固定输入要求同名导出与公开符号地址一致，冲突时停止更新。其他模块的入口跳板需要独立审阅。
- `extract.py --pdb` 直接读取二进制。仅给 `--pdb-publics` 文本时不能验证地址，只保留名字与标志。同时提供时用文本核对名字及重数。

### 1.2 exports.json

以下 JSON 示例只展示结构和部分记录。

```json
{
  "exports": [
    {
      "ordinal": 1,
      "name": "??0?$PatternProvider@VExpandCollapseProvider@DirectUI@@UIExpandCollapseProvider@@$00@DirectUI@@QEAA@XZ",
      "rva": "0x000EB4E0"
    }
  ]
}
```

导出按 ordinal 排序，稳定且确定。`name` 为真实导出名（C++ 修饰名或纯 C 名）。

### 1.3 symbols.json

```json
{
  "symbols": [
    {
      "mangled": "?<lambda_invoker_cdecl>@<lambda_120d0c6b51dc644cb63ed5c7fc62f6c3>@@CA@XZ",
      "kind": "static_method",
      "class": "<lambda_120d0c6b51dc644cb63ed5c7fc62f6c3>",
      "member": "<lambda_invoker_cdecl>",
      "is_exported": false,
      "is_virtual": false,
      "is_static": true,
      "is_const": false,
      "return_type": null,
      "params": [],
      "rva": "0x000A3440"
    }
  ]
}
```

- 每条记录 11 个字段，**显式存在**（值可为 null；不做 sparse 省略，避免 `.get()` 与 `["k"]` 语义分歧）
- kind 枚举：`method|static_method|ctor|dtor|operator|c_api|free_function|data|vftable|template|unknown`
  （`template`：实例化成员。无 `?$` 前缀的 9 个"模板类参数"方法沿用此值）
- `rva`：导出符号为导出表 RVA；publics 为节 VA+偏移换算的真实 RVA。**543 个 vftable 的 RVA
  是未来"反汇编推导继承链"的原料，必须保留**
- 导出符号条数恒等于 exports.json（4321）；publics（is_exported=false）来自 PDB
- **access 不在 schema 里**：从修饰名推导（成员 `@@` 后字母：A/C/E=private，I/K/M=protected，
  Q/S/U=public；静态数据看数字位 0/1/2）。多继承调整 thunk 需要另行检查
- **undecorated 不在 schema 里**：params/return_type 是解析器的推断，指针、数组和未修饰导出需要另行核对。需要原始
  undname 文本时由 mangled 即时重跑 llvm-undname

### 1.4 classes.json

```json
{
  "classes": [
    "ACCESSIBLEROLE",
    "AcceleratorBehavior",
    "AccessibleButton"
  ],
  "inheritance": {}
}
```

生成器为无状态纯函数。扩类 = 改此文件 + regen（覆盖成本显式化、可 review）。

### 1.5 vtable-slots.json（NameOrder 门禁的真值；**DLL bytes + symbols.json 的纯函数**）

```json
{
  "schema": 1,
  "classes": {
    "Button": {
      "rva": "0x00107F18",
      "slots": ["_EButton",
                ["IsRTL", "IsRTLReading"],
                ["IsContentProtected", "IsMSAAEnabled", "OnCustomDraw"],
                "GetContentStringAsDisplayed",
                "OnPropertyChanging"]
    }
  },
  "icf_groups": {"0x00104ED0": ["HWNDElementProvider", "TouchSelectPopupProvider"]}
}
```

**性质（这是它作为契约的真义）**：

- **纯函数、可重推导**：输出 = `dui70.dll 字节` + `pinned/symbols.json` 的
  纯函数（`extract-vtable-slots.py`）。**不读** `DirectUI/include/**`
  （读了自己要检测的排序 bug 就继承 bug）、**不读** `classes.json`
  （hand-curated、不可重推导）。它**不是手写真值表**：repro 门禁 **VirtualSlots**
  重推导并**逐字节比对**——手改表再重签 `pinned.sha256` 也逃不过 VirtualSlots
  （Inputs 只证"与签名一致"，无外部真值；原型实测过这条攻击路径）。
- **每槽恰一个元素，位置 == slot 序号**：`"Name"`（唯一解析）/
  `["N1",...]`（ICF 多候选，**取并集**，绝不取 `[0]`）/
  `[]`（未解析：thunk/int3/unknown）。`len(slots)` 恒等于真实槽数，
  结构上不可能发生序列位移。
- **icf_groups 是派生不是声明**：按 `rva` 等值分组（当前 4 组 / 9 类）。
  **没有 icf-groups.json 豁免表**——门禁读一张不受重推导约束的手写豁免表
  是新漏洞（把 103 类全写进去就能让 NameOrder 空过）。改 rva 伪造共享关系会被
  VirtualSlots 抓住。
- **规模**（26100 pin）：175 类 / 4645 槽 / 830,595 B；ModernProgressBar
  超 400 槽上限会**截断并打印告警**（绝不静默）。
- **刷新流程**：换 DLL 版本后 `extract-vtable-slots.py --slots
  pinned/vtable-slots.json` 重跑 + `ci_checks.py hash --write` 重签
  （与产物同 commit）。

## 2. 生成物与手写边界

- `emit_def.py` 连接导出表与符号类别。静态数据和虚表标记为 DATA。由 [verify_imports.py](verify_imports.py) 核对 PE 节与导入库成员。
- `emit_headers.py` 从模型生成声明和槽位占位符。未修饰 C 接口仅采用 [c_api.py](c_api.py) 审阅过的声明。[ABI 审阅说明](ABI.md) 记录证据边界。
- `emit_stub.py` 生成编译探针。探针允许定义静态成员以比较修饰名。消费者使用 dllimport，禁止在应用中定义 DUI70_BUILD_SYMBOL_PROBES。
- `DuiEnums.h` 和 `ChildrenView.h` 是手写头。前者依赖运行时反射，后者只支持已测的数组实例。新增手写头需要同步更新 ci_checks.py 的 HANDWRITTEN 集合。

## 3. 更新样本

在独立的干净检出中记录 DLL、PDB 与版本。先用 `extract.py --help` 核对换版选项，再依次复核导出、分类、类清单、人工长度、虚表和数组证据。保持 DLL 与 PDB 分目录，避免 dumpbin 读取相邻 PDB 改变输出。检查未知项和删除项后，再执行以下命令。

```powershell
python tools/dui-pipeline/ci_checks.py hash --write
python tools/dui-pipeline/regen.py
git diff -- pinned tools/dui-pipeline/pinned.sha256 DirectUI
```

提交候选后按 [验证说明](CI.md) 在干净检出重建，保留版本之间的差异。换版时应单独验证手写接口和布局。单纯更新散列不能代替这些检查。

## pinned/mi-tables.json (schema 4)

Produced by `extract-mi-tables.py --dll <dui70.dll> --symbols
pinned/symbols.json --lengths pinned/mi-interface-lengths.json`.
Two sections:

- `derived` -- a function of DLL bytes + symbols.json + the manual
  lengths input. repro.py gate BaseTables proves CONDITIONAL
  re-derivability (same committed manual input -> byte-identical
  derived section) and asserts manual == committed lengths input
  verbatim + schema == 4; it is NOT an independent proof of the
  manual values themselves. Per class:
  `primary` / `secondaries` tables with `identity`, `rva`, `slots`,
  `length_provenance` (`next-vftable` | `manual` | `manual-conflict`
  | `ignored-redundant` | `hard-stop` | `address-store` | `static-callbacks` | `unknown`), plus
  `ctor_vftable_references`: the rip-relative LEA references to the
  class's OWN vftables, bounded by the ctor's function extent --
  `scan: pdata-bounded` when .pdata covers the ctor, else
  `scan: symbol-bounded-safe` (the ctor symbol's own extent from the
  pinned symbols table, conservative cap); on this binary: 84
  pdata-bounded + 84 symbol-bounded-safe, 0 refused. ALL alias
  candidates at a target RVA kept, none dropped. SEMANTICS:
  reference-only evidence, order=ORDER-UNKNOWN; these are NOT stores
  (no this+offset write is traced) and NO base order, emission order,
  or declaration order is derived from the field. Move constructors
  (`$$QEAV` by-value&& parameter) count as constructors when a class
  has no other ctor.
- `manual` -- verbatim copy of mi-interface-lengths.json: human ABI
  inputs (Inputs-locked). Family-wide `interface_lengths` apply only
  where no `class_interface_lengths` entry exists. A manual value
  SHORTER than an in-binary visible bound is a CONFLICT: the table is
  emitted with its visible slots and `length_provenance:
  manual-conflict`, and consumers (VTableLayout, emitter) must refuse the class
  -- a human input may tighten an unobservable tail, never deny
  visible slots.

Consumers include the layout verifier, header generator and manual length tests.


### Anonymous x64 table boundaries

Both extractors bound a scan at the next named vftable or a non-code
pointer. Adjacent arrays may lack a public name. The shared byte-pattern
scanner can tighten the upper bound at an aligned RIP-relative LEA target
in non-executable data when either condition holds.

- **address-store** requires a nearby store of the same register and an
  entirely unnamed suffix of code pointers.
- **static-callbacks** requires at least two distinct function addresses.
  Every symbol at every address in the suffix must be a static method.

A named virtual member, mixed alias or unsupported instruction pattern
prevents the corresponding inference. These limits are heuristic.
A reference to an interior unnamed slot can resemble a separate table.
Review changed limits against constructor stores and other builds before
accepting a new pin. Neither provenance authorizes a new interface shape.
