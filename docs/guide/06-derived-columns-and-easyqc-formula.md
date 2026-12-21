# EasyQC 新增列与 EasyQC Formula

## 1. 为什么不是 SQL、Python 或完整 VBA

新增列需要同时覆盖数值计算、文本清理、路径拆分、多列组合、条件判断和固定值。SQL 对非技术用户过重，Python 会把任意代码执行引入普通表格操作，完整 VBA 又需要庞大语言运行时和对象模型。

EasyQC Formula 选择中间路线：一个受限的 Excel/VBA 风格表达式。它熟悉、可组合，但不是 VBA 本身：

- 没有语句、赋值、循环或对象；
- 没有 Python、SQL、正则表达式或用户函数；
- 没有文件、网络、进程或 GUI 访问；
- 不使用 `eval` 或 `exec`；
- 只允许登记过的操作符和函数。

因此安全边界不是“屏蔽几个危险词”，而是解析器根本无法表示任意代码。

## 2. 最小用法

在表格工作区点击“新增列”：

1. 输入不存在的新列名；
2. 编写一个 Formula；
3. 预览每一行的引用输入、结果和逐行错误；
4. 解决所有未处理错误；
5. 提交完整数据计算；
6. 最终值成为普通列。

示例：

```text
IF([site] = "A", UPPER(TEXTBEFORE([filename], "_")), "OTHER")
```

可选的开头 `=` 会被接受，因此 Excel 用户也可以写：

```text
=ROUND(([age] - [baseline_age]) / 12, 1)
```

## 3. 基本语法

### 3.1 列引用

列名写在方括号中：

```text
[filename]
[parent path]
[baseline_age]
```

若列名本身含 `]`，使用 `]]` 转义。Formula 只读取当前页面允许的源列；引用不存在或不在该数据域的列会在预览前失败。

### 3.2 字面量

文本使用双引号：

```text
"fixed value"
```

文本中的双引号写成两个双引号。数字可直接书写。空值应通过 `BLANK()` 表示，而不是依赖特殊 Python 值。

### 3.3 操作符

| 类别 | 语法 |
|---|---|
| 算术 | `+`、`-`、`*`、`/` |
| 比较 | `=`、`<>`、`<`、`<=`、`>`、`>=` |
| 逻辑 | `AND`、`OR`、`NOT` |
| 文本连接 | `&` |

使用括号明确优先级。例如：

```text
([age] >= 18) AND ([site] <> "excluded")
```

## 4. 多列与固定值

Formula 不限制只选一个源变量。直接在同一表达式中引用多个列：

```text
[parent path] & "/" & [filename]
```

```text
ROUND(([age] - [baseline_age]) / 12, 1)
```

不依赖任何源列时，写一个常量表达式：

```text
"baseline"
```

它会为每一行产生相同值。导入源没有 `easyqcid` 时，也可以先从名称提取，或在确定只有一行时生成固定身份；最终写入总名单仍必须通过唯一性校验。

## 5. 38 个允许函数

| 函数 | 典型用途 |
|---|---|
| `ABS(number)` | 绝对值 |
| `AVERAGE(a, b, ...)` | 非空数值的平均值；全空为空 |
| `BETWEEN(value, low, high)` | 数值是否在闭区间内 |
| `BLANK()` | 明确空值 |
| `COALESCE(a, b, ...)` | 取第一个非空值 |
| `CONTAINS(find_text, within_text)` | 是否包含固定文本（找不到为 FALSE，不报错） |
| `COUNT(a, b, ...)` | 非空值计数（不区分类型） |
| `EXTENSION(path)` | 文件扩展名 |
| `FIND(find_text, within_text)` | 查找文本位置 |
| `IF(condition, when_true, when_false)` | 条件分支 |
| `IFERROR(expression, fallback)` | 显式处理逐行错误 |
| `IFS(condition, a, b, ..., default)` | 多条件顺序取值，末参为默认值 |
| `INT(number)` | 向零截断取整 |
| `ISBLANK(value)` | 判断空值 |
| `LEFT(text, count)` | 左侧字符 |
| `LEN(text)` | 文本长度 |
| `LOWER(text)` | 小写 |
| `MAX(a, b, ...)` | 非空数值最大值（多名评分人最好分） |
| `MEDIAN(a, b, ...)` | 非空数值中位数（共识分） |
| `MID(text, start, count)` | 中间字符 |
| `MIN(a, b, ...)` | 非空数值最小值（多名评分人最差分） |
| `MOD(number, divisor)` | 除法余数，除数为零该行报错 |
| `PARENTPATH(path)` | 父路径 |
| `PATHNAME(path)` | 路径末端名称 |
| `RANDOM(seed)` | 固定种子的可复现随机数 |
| `RIGHT(text, count)` | 右侧字符 |
| `ROUND(number, digits)` | 舍入到 digits 位小数；正好是 5 时取偶数（2.5→2，3.5→4） |
| `SPLITPART(text, delimiter, index)` | 按分隔符取第 N 段（负数从尾部数；段数不够该行报错，没有分隔符时整段算第 1 段） |
| `STDEV(a, b, ...)` | 非空数值样本标准差（评分人分歧） |
| `STEM(path)` | 去除扩展名的名称 |
| `SUBSTITUTE(text, old_text, new_text)` | 文本替换 |
| `SUM(a, b, ...)` | 非空数值求和 |
| `TEXT(value)` | 值转文本（整数不带小数点） |
| `TEXTAFTER(text, delimiter)` | 分隔符之后文本 |
| `TEXTBEFORE(text, delimiter)` | 分隔符之前文本 |
| `TRIM(text)` | 清除首尾空白 |
| `UPPER(text)` | 大写 |
| `VALUE(value)` | 文本转数值 |

函数名不区分大小写，但文档建议使用大写，以便与列和文本区分。函数参数数量和类型由注册表校验；未知函数不会退化为 Python 调用。

### 文本与数值不会自动混用

`LEFT`、`RIGHT`、`MID` 等文本函数的结果始终按文本处理。例如：

```text
RIGHT("scan02", 2)          → 文本 "02"
VALUE(RIGHT("scan02", 2))   → 数字 2
```

新增文本列在保存、刷新和重新打开项目后仍保留前导零。文本 `"12"` 也不会仅因
看起来像数字就变为数值；要计算时使用 `VALUE([列名])`。已有真正的数值列继续
按数值参与运算、排序和筛选。空字符串与缺失值也分别保存。

为使 CSV 重载时保留类型，EasyQC 会在表格旁保存类型记录，例如：

```text
Table/easyqc_all.csv
Table/easyqc_all.csv.types.json
```

CSV 仍保存最终值，JSON 只记录必要的类型/空值信息，不保存公式，也不复制单元格
内容。复制或备份项目表格时请同时保留这两个文件。类型记录最多保留对应当前和
候选 CSV 的两份元信息，用于安全提交；这不是评分历史或公式历史。

无类型记录的旧 CSV 仍按原有导入规则读取；本次修复不能从已经变为 `2` 的历史值
反推出原来是 `02` 还是 `002`。已有类型记录与 CSV 不匹配或损坏时，软件会明确
报错，不会静默重猜类型。若确需在外部修改名单，请先保留原文件，将修改后的 CSV
以新文件名通过导入预览检查，再明确替换/合并；新文件没有类型记录时须重新检查
文本列，避免外部编辑器或导入推断已去掉前导零。

导入携带匹配类型记录的 CSV 会保留这些类型；普通导出的 CSV 和第三方软件
（例如 Excel）不一定识别 EasyQC 的类型 JSON，外部打开时仍需将编号列设为文本。
旧版本 EasyQC 不识别这份类型记录，请不要用旧版本继续改写同一份名单。

## 6. 常用配方

### 6.1 从文件名提取站点与身份

```text
UPPER(TEXTBEFORE([filename], "_"))
```

### 6.2 构造完整路径

```text
[root] & "/" & [relative_parent] & "/" & [filename]
```

若中间列可能为空，可用条件避免多余分隔符：

```text
IF(ISBLANK([relative_parent]), [root] & "/" & [filename], [root] & "/" & [relative_parent] & "/" & [filename])
```

### 6.3 文件名、stem 与后缀

```text
PATHNAME([image_path])
STEM([image_path])
EXTENSION([image_path])
```

### 6.4 清理标签

```text
UPPER(TRIM(SUBSTITUTE([raw_label], "-", "_")))
```

### 6.5 数值换算

```text
ROUND(([age_months] / 12), 1)
```

### 6.6 缺失值回退

```text
COALESCE([preferred_path], [fallback_path], "missing")
```

### 6.7 捕获显式计算错误

```text
IFERROR(VALUE([age_text]), BLANK())
```

`IFERROR` 表示用户明确接受一个回退规则。系统不会自动把错误替换为空值。

### 6.8 多名评分人的最差分与共识分

评分值保存为文本（例如 `"3"`），数值聚合前用 `VALUE` 转换：

```text
MIN(VALUE([模块A.rater1.score1]), VALUE([模块A.rater2.score1]))
MEDIAN(VALUE([模块A.rater1.score1]), VALUE([模块A.rater2.score1]), VALUE([模块A.rater3.score1]))
```

聚合函数逐行跳过空值：某位评分人未评不影响其他人；整行全空结果为空。
`STDEV(...)` 可度量评分人分歧，`COUNT(...)` 可统计该行已评人数。

### 6.9 拆开复合身份号

```text
SPLITPART([easyqcid], "_", 1)    → 第一段（被试号）
SPLITPART([easyqcid], "_", -1)   → 最后一段（模态/run）
```

正数从头部数，负数从尾部数；段序号越界该行报错，会在预览中列出。

### 6.10 评分分档

```text
IFS([score] >= 3, "pass", [score] >= 1, "review", "fail")
```

按顺序取第一个为真的条件；最后一个参数是全不满足时的默认值。

## 7. 预览和提交

预览对要计算的每一行求值，并把每行的引用输入、计算结果和错误并列显示（可只看出错或结果为空的行）。它解决两个问题：

- 用户能看到表达式如何解释真实列值；
- 一行失败不会只给出模糊的“公式无效”。

要计算的行默认是整张表，与表格当前的筛选无关。表格设了筛选时，可勾选“只计算筛选出的 N 行”：预览和提交都只对这些行求值，其余行不计算（新列留空，覆盖同名列时保留原值）。内置函数逐行计算，所以这些行的值与对整张表计算时相同；例外是 `RANDOM`（按行的先后取随机数）和按整列计算的自定义函数（只看到这些行）。

提交时在 Core 中对同样的行重新计算，并核对源状态未过期。存在未由 `IFERROR` 处理的逐行错误时，整个新增列提交被阻止；原表和目标列保持不变。只计算筛选出的行时，其余行即使会出错也不阻止提交，因为它们不被计算。

## 8. Formula 的保存语义

EasyQC 只保存计算后的普通值：

```text
Formula/AST/模板状态  --不保存-->
最终列值              --保存-->
```

这意味着：

- 以后修改源列不会自动重算派生列；
- 项目不需要长期兼容旧公式解释器；
- 结果 CSV 可被其他软件直接读取；
- 若需要复现公式，用户应在项目方法文档中另行记录表达式。

现有目标列不能被覆盖。若要改变派生列，应先通过明确的列删除流程删除旧列，再创建新列；这避免一次 Formula 误操作静默改写原始数据。

## 9. 三个页面的数据边界

### 9.1 质控名单导入

输入是刚刚导入的完整草稿，而不是当前项目总名单；提交结果留在草稿，直到执行导入写入。

### 9.2 质控总名单

输入是总名单普通列；提交结果持久化到 `easyqc_all.csv`。

### 9.3 质控结果

界面可以从总名单普通列新增列并写回总名单，但不会提供 `<module>.<rater>.<field>` 等评分派生列作为 Formula 输入。否则一次结果刷新就可能改变公式输入，从而形成循环或不可追溯依赖。

## 10. 资源与安全限制

单个表达式限制为：

- 最长 4,096 个字符；
- 最多 256 个 AST 节点；
- 最大嵌套深度 32。

这些限制同时控制错误复杂度和资源消耗。Formula 不是通用编程语言，也不是查看器命令：它不能启动 Shell，即使某个查看器命令组选了 Shell（`shell=True`），也不会扩大 Formula 权限。

## 11. 失败行为

| 情况 | 行为 |
|---|---|
| 目标列已存在 | 提交前拒绝，不覆盖 |
| 引用列不存在 | 解析/绑定失败 |
| 未知函数或参数错误 | 明确指出函数合同问题 |
| 某些行转换失败 | 在预览中标记；未处理则阻止提交 |
| 表在后台发生变化 | 旧任务结果被判为过期，不写回 |
| 表达式超长/过深/节点过多 | 在执行完整数据前拒绝 |

## 12. 相关文档

- [质控名单与表格工作区](05-qc-list-and-table-workspace.md)
- [常量、模块与外部查看器](07-constants-modules-and-viewers.md)
- [可靠性、性能与平台](09-reliability-performance-and-platforms.md)
