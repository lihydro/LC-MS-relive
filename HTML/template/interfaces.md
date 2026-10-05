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
| `LCMS.reset()` | 清空全部图表与下拉/列表、隐藏结果区、恢复初始状态 |

## 3. 回调接口（页面 → 后端）

直接给 `LCMS` 上的属性赋函数即可；同时页面也会在 `document` 上派发同名 CustomEvent，两种方式任选。

| 回调属性 | DOM 事件 | 触发时机 | 参数 / event.detail |
|---|---|---|---|
| `LCMS.onViewLibrary` | `lcms:view-library` | 点击顶栏**"查看质谱库"**（预留接口，页面本身无跳转） | 无 |
| `LCMS.onStartML` | `lcms:start-ml` | 点击**"开始机器学习分析"** | 无 |
| `LCMS.onUpload` | `lcms:upload` | 谱图文件上传成功 | `{ file, type, response }` |
| `LCMS.onRawSelectChanged` | `lcms:raw-select` | 上半区 保留时间下拉变化 或 相似度列表**双击** | `{ rt, spectrumId, spectrumName, similarity }` |
| `LCMS.onMlSelectChanged` | `lcms:ml-select` | 下半区 同上 | 同上 |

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

## 4. 关键 DOM 锚点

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

## 5. 备注

- **色谱图与质谱图**：均为**白底黑线**专业风格，无美化特效，暂不支持解码逻辑以外的额外处理（后端直接给原始数组即可）。
- 顶栏动态图标引用仓库根目录的 `../../logo_foreground.png`（与 index.html 同款 SLG 渐变 Logo，慢速水平旋转 + 周期性显隐），部署时请保持该相对路径可达。
- 图表为原生 Canvas 绘制（无第三方依赖），窗口尺寸变化自动重绘。
- 本地预览：仓库根目录起 HTTP 服务后访问 `/HTML/template/analize.html`。
