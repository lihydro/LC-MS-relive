# analize.html 预留接口说明

分析核心页面：`HTML/template/analize.html`（首页"开始分析"按钮入口，风格与 index.html 统一）。
所有接口挂载在全局对象 **`window.LCMS`** 上，页面加载完成后即可由后端/外层 JS 调用。
所有 `set*` 接口的入参均支持两种形式：**普通 JS 对象** 或 **base64 编码的 JSON 字符串**（接口内部自动解码）。

---

## 1. 数据注入接口

### `LCMS.setRawData(payload)`
注入"原始谱图与谱库比对"区（上半区）的全部数据。

### `LCMS.setMlData(payload)`
注入"机器学习智能分析结果"区（下半区）的数据。**调用后自动**：隐藏等待动画、恢复"开始机器学习分析"按钮文字、显示结果区并平滑滚动至该区域。

### payload 数据格式（两个接口同构）

| 字段 | 类型 | 说明 |
|---|---|---|
| `lc` | `{ rt: number[], intensity: number[] }` | 液相色谱图数据（rt 保留时间/min，intensity 强度） |
| `ms` | `{ mz: number[], intensity: number[] }` | 质谱图数据（mz 质荷比，intensity 强度） |
| `library_ms` | 单条谱 `{ mz:[], intensity:[] }` 或映射 `{ "谱名": {mz:[], intensity:[]} }` | 谱库比对质谱图。传映射时，与相似度列表联动：选中某候选自动切换显示对应谱 |
| `rt_options` | `[{ value, label }]` 或 `["2.31", ...]` | 保留时间下拉选项（纯字符串数组自动补 ` min` 后缀） |
| `similar_spectra` | `[{ id, name, similarity }]` | 相似质谱**滚动列表**选项；`similarity` 兼容 0~1 小数与 0~100 百分数，显示为 `名称 — 93.2%` |

所有字段均可选；缺省时对应图表保持占位、列表/下拉保持禁用。

```js
// 示例
LCMS.setRawData({
  lc: { rt: [1, 2, 3, 4], intensity: [10, 40, 90, 20] },
  ms: { mz: [100, 200, 300], intensity: [30, 80, 50] },
  library_ms: { "Caffeine": { mz: [100, 195], intensity: [40, 100] } },
  rt_options: [{ value: "2.31", label: "2.31 min" }],
  similar_spectra: [
    { id: "S1", name: "Caffeine", similarity: 0.932 },
    { id: "S2", name: "Theobromine", similarity: 0.871 }
  ]
});
```

### `LCMS.setLibrarySpectrum(spec, name?, region?)`
单独更新"谱库比对质谱图"显示框（用于后端在用户选择候选后下发对应谱图）。
- `spec`：`{ mz: number[], intensity: number[] }`（或 base64(JSON)）
- `name`：可选，谱名
- `region`：`'raw'`（默认，上半区）| `'ml'`（下半区"机器学习库质谱图"）

---

## 2. 谱图上传（侧栏"选择上传谱图"卡片）

位于上半区侧栏顶部。用户先在**液质联用谱图 / 单质谱**中二选一，再点击虚线框选择文件，最后点"上传到后端"提交。

| 类型 | 允许后缀（大小写不敏感） | `remark` 字段值 |
|---|---|---|
| 液质联用谱图（默认） | `.raw` / `.mzML` | `液质联用谱图` |
| 单质谱 | `.mzML` / `.csv` | `单质谱` |

- **后端接口**：`POST /api/upload/`（与 upload.html 一致），`multipart/form-data`，字段 `file`（文件）+ `remark`（谱图类型）。
- 后缀前端校验不通过时直接提示且不发送请求；切换类型会清空已选文件。
- 上传结果：状态区显示成功/失败信息（失败含后端 `detail` 或 HTTP 状态码）。
- **成功回调**：`LCMS.onUpload({ file, type, response })` 或监听 DOM 事件 `lcms:upload`（`event.detail` 同形，`type` 为 `'lcms'` / `'ms'`）。

## 3. 流程/状态控制接口

| 接口 | 说明 |
|---|---|
| `LCMS.startLoading()` | 手动进入等待状态（按钮转圈 + 显示华丽等待动画） |
| `LCMS.stopLoading()` | 手动退出等待状态（`setMlData` 会自动调用） |
| `LCMS.startSimCompare(opt?)` | 显示"相似度比对"等待动画（背景文件夹查询 + 前景实时折线图），`opt.caption` 可自定义文案 |
| `LCMS.stopSimCompare()` | 隐藏上述比对等待动画 |
| `LCMS.reset()` | 清空全部图表与下拉/列表、隐藏结果区与全部等待动画、恢复初始状态 |

> **三处等待动画**（均在对应显示框内播放，不改变显示框尺寸）：
> ① 液相色谱分析（`#chartRawLc`）—— 倒 Ω 形软管内液体左→右流动，底部小字"正在分析液相色谱"；
> ② 质谱解析（`#chartRawMs`）—— 粒子从左向右轰击原子核（上传后首个默认质谱、以及切换质谱时触发）；
> ③ 相似度比对（`#chartLibMs`）—— 背景文件夹查询动画 + 前景"相似度 × 分析时间"实时折线图（见 §5.3）。

## 4. 回调接口（页面 → 后端）

直接给 `LCMS` 上的属性赋函数即可；同时页面也会在 `document` 上派发同名 CustomEvent，两种方式任选。

| 回调属性 | DOM 事件 | 触发时机 | 参数 / event.detail |
|---|---|---|---|
| `LCMS.onViewLibrary` | `lcms:view-library` | 点击顶栏**"查看质谱库"**（预留接口，页面本身无跳转） | 无 |
| `LCMS.onStartML` | `lcms:start-ml` | 点击**"开始机器学习分析"** | 无 |
| `LCMS.onUpload` | `lcms:upload` | 谱图文件上传成功 | `{ file, type, response }` |
| `LCMS.onRawSelectChanged` | `lcms:raw-select` | 上半区 保留时间下拉变化 或 相似度列表**双击** | `{ rt, spectrumId, spectrumName, similarity }` |
| `LCMS.onMlSelectChanged` | `lcms:ml-select` | 下半区 同上 | 同上 |
| `LCMS.onAskForTime` | `lcms:ask-for-time` | 手动输入保留时间后点击**"确认"**（详见 §5.1） | `{ uuid, file, rt, unit, peak_ms1_index, peak_n }` |
| `LCMS.onAddMoreBitch` | `lcms:add-more-bitch` | 弹窗中点击**"确认加入"**（详见 §5.2） | `{ uuid, file, name, library, peak_ms1_index, peak_n, rt_min }` |
| `LCMS.onSimTimeline` | `lcms:sim-timeline` | 页面调用 `LCMS.setSimTimeline(...)` 时（详见 §5.3） | 同 `setSimTimeline` 入参 |
| `LCMS.onScanScope` | `lcms:scan-scope` | 点击扫库范围卡片的**"确定"**时（详见 §5.4） | `{ scope, label, isDefault }` |

> **相似度列表交互规则**：单击 = 仅本地预览（高亮选中 + 更新相似度条 + 联动谱库图）；双击 = 确认选择并触发回调，把选中值返回后端。

```js
// 示例：接管"查看质谱库"
LCMS.onViewLibrary = function () { location.href = '/library.html'; };

// 示例：用户双击候选谱后回传后端
LCMS.onRawSelectChanged = function (sel) {
  // sel = { rt: "2.31", spectrumId: "S1", spectrumName: "Caffeine", similarity: 0.932 }
  fetch('/api/select', { method: 'POST', body: JSON.stringify(sel) });
};
```

---

## 5. 预留接口（本次新增：AskForTime / AddMoreBitch / setSimTimeline / setScanScope）

> 这些接口**当前只在前端实现**：页面已在 `window.LCMS` 上暴露方法、并派发 DOM 事件；后端可随后按下方"建议端点"接入。
> 接口未接入时页面**不会报错**，仅在状态区提示"预留接口待后端接入"（方法返回 `status: 'pending'`）。

### 5.1 `LCMS.AskForTime(payload)` — 手动输入的保留时间回传后端

**触发位置**：侧栏「液相色谱保留时间」卡片下方的**输入框 + "确认"按钮**（输入框内按回车亦可提交）。

| 入参字段 | 类型 | 说明 |
|---|---|---|
| `uuid` | string | 当前选中的上传文件 uuid |
| `file` | string \| null | 上传时的原始文件名 |
| `rt` | number | 用户手动输入的保留时间 |
| `unit` | string | 固定为 `'min'` |
| `peak_ms1_index` | number \| null | 若已选中某个峰则附上其索引，否则 `null` |
| `peak_n` | number \| null | 峰的序号，否则 `null` |

- **建议后端端点**：`POST /api/ask-for-time`（`application/json`），返回 `{ "code": 0, ... }` 视为成功。
- **返回值**：`Promise<{ status: 'ok' | 'pending', data?, status_code? }>`（`pending` = 后端端点尚未实现）。
- **回调 / 事件**：`LCMS.onAskForTime(payload)` 或 `document` 上的 `lcms:ask-for-time`（`event.detail` = payload）。**赋了回调后，页面不再发起默认请求**，完全交由回调处理。
- **校验**：非数字 / 负数 / 未选择文件时会就地提示且不发送。

### 5.2 `LCMS.AddMoreBitch(payload)` — 重命名质谱并加入指定谱库

**触发位置**：侧栏「加入指定质谱库」卡片 → 点击**"重命名并加入谱库"** → 弹出**选择框**（可重命名 + 选择目标谱库）→ 点击**"确认加入"**。

- 该功能对用户是**可选项**；仅在已选中质谱时按钮可用（**纯质谱文件亦可加入**，此时无保留时间）。

| 入参字段 | 类型 | 说明 |
|---|---|---|
| `uuid` | string | 当前选中的上传文件 uuid |
| `file` | string \| null | 上传时的原始文件名 |
| `name` | string | 重命名后的谱图名称。**默认值 = 文件名(去扩展名) + 保留时间**，如 `18_3.421min`；纯质谱无保留时间时仅为文件名 |
| `library` | string | 目标谱库：`'ass'`（LC-GC 谱库）\| `'bitch'`（单质谱谱库） |
| `peak_ms1_index` | number \| null | 目标峰的索引（纯质谱为 `null`） |
| `peak_n` | number \| null | 目标峰的序号（纯质谱为 `null`） |
| `rt_min` | number \| null | 目标峰的保留时间 / min（纯质谱为 `null`） |

- **建议后端端点**：`POST /api/library/add`（`application/json`），返回 `{ "code": 0, ... }` 视为成功。
- **返回值**：`Promise<{ status: 'ok' | 'pending', data?, status_code? }>`。
- **回调 / 事件**：`LCMS.onAddMoreBitch(payload)` 或 `document` 上的 `lcms:add-more-bitch`（`event.detail` = payload）。**赋了回调后，页面不再发起默认请求**。

```js
// 示例：后端接入后接管两个预留接口
LCMS.onAskForTime = function (p) {
  // p = { uuid, file, rt, unit, peak_ms1_index, peak_n }
  return fetch('/api/ask-for-time', { method: 'POST', body: JSON.stringify(p) });
};
LCMS.onAddMoreBitch = function (p) {
  // p = { uuid, file, name, library, peak_ms1_index, peak_n, rt_min }
  return fetch('/api/library/add', { method: 'POST', body: JSON.stringify(p) });
};
```

### 5.3 `LCMS.setSimTimeline(payload)` — 相似度实时折线（后端 JSON 驱动）

**触发位置**：上半区「质谱库比对质谱图」显示框（`#chartLibMs`）。在液相色谱/原始质谱分析完成、开始请求对比时，页面在该框内叠加"相似度比对"等待层：**背景为文件夹查询动画**，**前景为以"原始质谱相似度 × 分析时间"实时绘制的折线图**。

折线图的表现方式：**只显示最近一段窗口的点**（不显示完整曲线），纵轴按当前数据范围自适应缩放，以最大化地表达**上升趋势**；末端为脉动的**红色圆点**，红点上方标注**当前相似度百分比**。

**数据流**：后端在相似度比对过程中持续产出进度点，前端接收后实时重绘折线。前端已暴露：

| 接口 | 说明 |
|---|---|
| `LCMS.setSimTimeline(payload)` | 推入一批/一个进度点并实时重绘折线，同时派发回调与 DOM 事件 |
| `LCMS.startSimCompare(opt?)` | 手动显示"相似度比对"等待层（`opt.caption` 可自定义底部文案） |
| `LCMS.stopSimCompare()` | 手动隐藏该等待层 |

**入参 `payload`** 支持两种形式（对象 或 base64(JSON)）：

| 字段 | 类型 | 说明 |
|---|---|---|
| `points` | `[{ t, similarity }]` | 进度点数组：`t` 为分析时间 / s，`similarity` 为原始质谱相似度（**0~1 小数**，亦兼容 0~100 百分数） |
| `t` / `similarity` | number | 亦可单点直传（等价于只含一个点的 `points`） |
| `done` | boolean | 可选，`true` 表示比对结束（折线定格 + 文案"相似度比对完成"，随后自动收起等待层） |
| `caption` | string | 可选，覆盖底部小字文案 |

- **建议后端端点**：`GET /api/sim-timeline?uuid=<文件uuid>`（SSE 或轮询 JSON `{ "points": [...] }`）。
- **返回值**：无（纯前端渲染接口）。页面在等待层未显示时会自动创建；`points` 为空时忽略。
- **回调 / 事件**：`LCMS.onSimTimeline(payload)` 或 `document` 上的 `lcms:sim-timeline`（`event.detail` = payload）。
- **演示模式**：当前后端逻辑未接入，页面内置一个 **5 秒确定性演示动画**（`SIM_COMPARE_DEMO = true`，`SIM_DEMO_MS = 5000`）跑完即结束。**接入真实数据时**：在 `analize.html` 内放开被三段引号注释的「真实数据接入逻辑」块（`LCMS.setSimTimeline` 示例实现 + `pollSimTimeline(uuid)` 轮询/SSE），并把 `SIM_COMPARE_DEMO` 置为 `false`。

```js
// 示例：后端联调时，页面侧改为轮询真实进度
// （analize.html 中已有注释好的等价实现，放开注释即可）
// const t0 = Date.now();
// setInterval(() => {
//   fetch('/api/sim-timeline?uuid=' + uuid)
//     .then(r => r.json())
//     .then(d => LCMS.setSimTimeline({ points: d.points, done: d.done }));
// }, 400);
```

---

### 5.4 `LCMS.setScanScope(val?)` — 选择扫库范围（针对性扫库）

**触发位置**：侧栏「**选择扫库范围**」卡片（位于「加入指定质谱库」与「质谱对比相似度」两卡片之间）的**下拉框 + "确定"按钮**。

**用途**：让用户在比对前指定**只在某个谱库内检索**（针对性扫库），而不是每次都扫全部谱库。谱库清单与 `saves.html` **共用同一份来源**——内置两库固定，用户自建库读自 `localStorage` 的 `lcms.libs.v1`（见 `saves.md` §8.2）。

| 下拉选项 | 提交值 `scope` | 说明 |
|---|---|---|
| 默认谱库（全部） | `'__default__'` | **默认选中**。完全沿用改动前的行为：按后端默认数据集整体比对，**不改变任何既有请求** |
| 全扫（所有谱库） | `'__all__'` | 遍历全部谱库检索 |
| 内置/自建谱库（逐个列出） | 谱库 `type`（如 `ass` / `bitch` / `lib…`） | 仅在该谱库内检索 |

- **接口签名**：`LCMS.setScanScope(val?)` → 返回 `{ scope, label, isDefault, options: [{ type, label }] }`
  - `val` 省略时**只读取**当前范围与可选项，不改变选择；
  - `val` 传 `'__default__'` / `'__all__'` / 任一谱库 `type` 时，写入选择并触发回调。
- **回调 / 事件**：`LCMS.onScanScope({ scope, label, isDefault })` 或 `document` 上的 `lcms:scan-scope`（`event.detail` 同）。
- **后端接入点**：后端在收到比对请求（`GET /api/compare/`）时，可新增一个可选查询参数（建议 `library` 或 `scope_type`）承接该值；`'__default__'` 时按原逻辑处理即可。**在接入前，本控件只记录与广播选择，不影响既有比对结果，也不会报错。**
- **谱库清单刷新时机**：下拉框获得焦点 / 鼠标按下（展开）时按最新 `lcms.libs.v1` 重建选项，因此在 `saves.html` 新建的库回到本页即可选到。

```js
// 示例：让比对只在「黄酮类标准品谱库」内进行
LCMS.onScanScope = function (s) {
  // s = { scope: 'lib_a1b2c3', label: '黄酮类标准品谱库', isDefault: false }
  fetch('/api/compare/?uuid=' + uuid + '&library=' + encodeURIComponent(s.scope));
};

// 示例：读取当前可选的谱库范围
var cur = LCMS.setScanScope();   // 不传参 = 只读
console.log(cur.label, cur.options);
```

---

## 6. 关键 DOM 锚点

| id | 位置 |
|---|---|
| `btnViewLibrary` | 顶栏"查看质谱库"按钮（预留接口） |
| `btnBackHome` | 顶栏"回到主菜单"（已链接 `index.html`） |
| `fileDrop` / `fileInput` / `btnUpload` / `uploadStatus` | 上半区侧栏"选择上传谱图"卡片：文件选择框 / 隐藏 input / 上传按钮 / 状态区 |
| `.type-btn[data-type]` | 谱图类型二选一按钮（`lcms` / `ms`） |
| `chartRawLc` / `chartRawMs` / `chartLibMs` | 上半区：液相色谱图 / 原始质谱图 / 质谱库比对质谱图 |
| `selectRtRaw` | 上半区：保留时间下拉（原生 `<select>`） |
| `simListRaw` | 上半区：相似度滚动列表（一屏 5 条，可滚动） |
| `simMeterRaw` / `simMeterMl` | 相似度进度条（单击选中后自动显示） |
| `btnStartML` | "开始机器学习分析"按钮（`.loading` 类控制转圈态） |
| `mlLoading` | 华丽等待动画容器（`hidden` 属性控制显隐） |
| `sectionMl` | 机器学习结果区（`hidden` 属性控制显隐） |
| `chartMlLc` / `chartMlMs` / `chartMlLib` | 下半区：机器学习液相色谱图 / 原质谱图 / 机器学习库质谱图 |
| `selectRtMl` | 下半区：保留时间下拉 |
| `simListMl` | 下半区：相似度滚动列表 |
| `inputRtRaw` / `btnRtConfirm` / `rtStatus` | 保留时间卡片下方：手动输入框 / "确认"按钮 / 状态区（预留接口 `AskForTime`） |
| `btnAddToLib` / `addLibStatus` | 侧栏"加入指定质谱库"卡片：入口按钮 / 状态区（预留接口 `AddMoreBitch`） |
| `selectScanScope` / `btnScanScope` / `scanScopeStatus` | 侧栏"选择扫库范围"卡片：谱库下拉 / "确定"按钮 / 当前范围状态区（详见 §5.4） |
| `addLibModal` / `addLibInfo` / `addLibName` / `addLibSelect` / `addLibModalStatus` / `btnAddLibConfirm` / `btnAddLibCancel` | "重命名并加入质谱库"弹窗：遮罩容器 / 来源信息 / 名称输入 / 目标谱库下拉 / 状态区 / 确认按钮 / 取消按钮 |
| `.chart-body .wait-layer` | 等待动画图层（覆盖在对应 `.chart-body` 内，`data-kind="lc" / "ms" / "sim"`，不改变显示框尺寸） |
| `.chart-body .wait-layer[data-kind="sim"] .sim-line` | 相似度折线画布容器（`#chartLibMs` 内的前景折线图，`canvas` 由 JS 插入） |

## 7. 备注

- **色谱图与质谱图**：均为**白底黑线**专业风格，无美化特效，暂不支持解码逻辑以外的额外处理（后端直接给原始数组即可）。
- 顶栏动态图标引用仓库根目录的 `../../logo_foreground.png`（与 index.html 同款 SLG 渐变 Logo，慢速水平旋转 + 周期性显隐），部署时请保持该相对路径可达。
- 图表为原生 Canvas 绘制（无第三方依赖），窗口尺寸变化自动重绘。
- 本地预览：仓库根目录起 HTTP 服务后访问 `/HTML/template/analize.html`。
