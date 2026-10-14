# saves.html 预留接口说明

质谱谱库查询页面：`HTML/template/saves.html`，视觉风格与同目录 [analize.html](file:///e:/LH_ohyear/LC-MS-relive/HTML/template/analize.html) 完全统一（同款粒子背景、带 logo 与模型名称的顶栏、青蓝色半透明卡片）。

- 本页面**只改动 saves.html**，不修改主程序；后端按本文档实现接口即可联通。
- 本文档涵盖 **6 个 HTTP 接口**：§1 查询、§2 详情、§3 谱库管理（新建 / 重命名 / 删除）、§4 导入本地文件。其中 §1 / §2 为原有约定；**§3 / §4 为本次新增、后端尚未实现**（前端已用本地兜底，见 §8.2）。
- 所有请求使用**相对路径**（由后端同域部署 / 反向代理），未硬编码域名，CORS 已由主程序全局放开。
- 页面加载后会**自动发起一次默认查询**（`type=ass`、空关键字）。

---

## 0. 谱库类型与谱库列表（选框 → 后端取值）

页面顶部的谱库选区是**互斥单选**，其内容由「内置 2 库 + 用户自建库」动态组成。

### 0.1 两个内置谱库（受保护）

| 选框文案 | 提交给后端的值 `type` | `builtin` | 默认 | 可否重命名 / 删除 |
|---|---|---|---|---|
| LC-GC谱库 | `ass` | `true` | ✅ 选中 | ❌ 禁止 |
| 单质谱谱库 | `bitch` | `true` | | ❌ 禁止 |

- 内置两库的文案与 `type` **固定不变**，后端不应允许其被重命名或删除。
- 前端已做界面层拦截：内置库的「重命名 / 删除」按钮为禁用态；即使绕过界面调用 `SAVES.deleteLibrary('ass')` 也会被拒绝。
- **后端请一并校验并返回 `403`**，防止绕过前端直接调用（见 §3.4）。
- 内置两库**允许导入本地文件**（禁止的只是改名与删除）。

### 0.2 用户自建谱库

- 后端接口未接入时，新建库由前端生成临时 `type`：`'lib' + Date.now().toString(36) + 4 位随机串`（示例 `libmv7y1zeo0x1n`），并连同 `label` 存入 `localStorage`。
- **若后端实现 §3.1 创建接口，请在响应里返回权威 `type`**，前端将用它替换上面的临时值。
- 自建库与内置库共用同一套 `type` 语义：`type` 会作为 `GET /api/library/list` 的查询参数**原样**传给后端。

> 切换选框会立即按当前搜索关键字重新查询。

---

## 1. 查询 / 搜索谱库

- **接口地址**：`GET /api/library/list`
- **查询参数（Query String）**：

| 参数 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `type` | string | 是 | 谱库类型：`ass`（LC-GC谱库）或 `bitch`（单质谱谱库） |
| `keyword` | string | 否 | 搜索关键字（化合物名称 / 分子式 / CAS / m/z 等）；空串或缺省表示返回全部 |

- **触发时机**：页面初次加载、切换谱库选框、点击「搜索」按钮、搜索框内按回车。
- **请求示例**：
  ```http
  GET /api/library/list?type=ass&keyword=caffeine
  Accept: application/json
  ```

### 响应：`200 OK`

推荐返回统一信封，`data` 为 `{ total, items }`：

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "total": 2,
    "items": [
      {
        "id": "MBR000123",
        "name": "Caffeine",
        "formula": "C8H10N4O2",
        "mw": 194.19,
        "precursor_mz": 195.0877,
        "adduct": "[M+H]+",
        "rt": 2.31,
        "ion_mode": "POSITIVE",
        "collision_energy": "20 eV",
        "cas": "58-08-2",
        "source": "MassBank"
      },
      {
        "id": "MBR000456",
        "name": "Theobromine",
        "formula": "C7H8N4O2",
        "mw": 180.16,
        "precursor_mz": 181.072,
        "adduct": "[M+H]+",
        "rt": 1.84,
        "ion_mode": "POSITIVE",
        "collision_energy": "20 eV",
        "cas": "83-67-0",
        "source": "MassBank"
      }
    ]
  }
}
```

### `items` 条目字段（列表“全信息”列）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | string / number | **是** | 条目唯一编号，双击时回传后端以获取详情 |
| `name` | string | 建议 | 化合物 / 谱图名称 |
| `formula` | string | 否 | 分子式 |
| `mw` | number | 否 | 分子量 |
| `precursor_mz` | number | 否 | 前体（母）离子 m/z（兼容驼峰 `precursorMz`） |
| `adduct` | string | 否 | 加合离子形式，如 `[M+H]+` |
| `rt` | number | 否 | 保留时间（min） |
| `ion_mode` | string | 否 | 离子模式，如 `POSITIVE` / `NEGATIVE`（兼容 `ionMode`） |
| `collision_energy` | string / number | 否 | 碰撞能量（兼容 `collisionEnergy`） |
| `cas` | string | 否 | CAS 登记号 |
| `source` | string | 否 | 来源数据库 |
| **任意额外字段** | any | 否 | 后端多返回的字段会**自动追加为新列**，无需前端改动 |

> **“全信息”渲染规则**：列由后端实际返回的字段动态生成——已知字段按上表固定顺序与中文表头排列；未识别字段按字段名字母序追加在最后，表头显示原始字段名。因此后端可放心返回完整字段，前端不会隐藏任何信息。数组字段显示为 `[ N 项 ]`，含 `mz`+`intensity` 的谱图对象显示为 `[ N 个峰 ]`。

### 响应兼容性（以下形式前端均能识别）

```jsonc
{ "code": 0, "data": { "items": [ /* ... */ ] } }   // 推荐：统一信封
{ "items": [ /* ... */ ], "total": 2 }               // 直接业务对象
[ /* 条目数组，直接放在 data 或顶层 */ ]              // 裸数组
{ "records": [ /* ... */ ] }                          // records 别名
```

### 错误响应

- HTTP 非 2xx 时，列表区显示错误遮罩；优先展示后端返回体中的 `detail`，否则展示 `HTTP <状态码>`。
- 网络异常显示「请求错误：…」。
- 查询成功但条目为空时显示空态「暂无符合条件的谱库条目」。

---

## 2. 获取详细质谱（双击列表行）

- **接口地址**：`POST /api/library/detail`
- **请求头**：`Content-Type: application/json`
- **请求体**：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `type` | string | 是 | 当前谱库：`ass` / `bitch` |
| `id` | string / number | 是 | 被双击行的 `id`（对应列表条目） |

- **触发时机**：在结果列表某一行上**双击**（单击仅高亮，不发请求）。
- 请求发出的同时，页面会先在本页打开一个**弹窗小窗口**并显示“加载中”。
- **请求示例**：
  ```http
  POST /api/library/detail
  Content-Type: application/json

  { "type": "ass", "id": "MBR000123" }
  ```

### 响应：`200 OK`

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "id": "MBR000123",
    "name": "Caffeine",
    "formula": "C8H10N4O2",
    "mw": 194.19,
    "precursor_mz": 195.0877,
    "adduct": "[M+H]+",
    "rt": 2.31,
    "ion_mode": "POSITIVE",
    "collision_energy": "20 eV",
    "cas": "58-08-2",
    "source": "MassBank",
    "ms": {
      "mz": [195.0877, 138.0662, 110.0712, 69.1, 57.1],
      "intensity": [100, 62.4, 28.1, 5.2, 3.7]
    },
    "meta": {
      "instrument": "ESI-QTOF",
      "license": "CC BY",
      "contributor": "MassBank EU"
    }
  }
}
```

### `data` 详情字段说明

| 字段 | 类型 | 说明 |
|---|---|---|
| 基础字段 | — | 与列表条目相同（`id`/`name`/`formula`/`mw`/`precursor_mz`/`adduct`/`rt`/`ion_mode`/`collision_energy`/`cas`/`source`），用于弹窗标题与信息卡 |
| `ms` | `{ mz: number[], intensity: number[] }` | **详细质谱棒状图数据**（见下） |
| `spectrum` | 同上 | `ms` 的别名，二者其一即可 |
| `meta` | `object` | 任意附加“键值对”，会以信息卡形式逐条展示（仪器、许可、贡献者等） |

**谱图数据约定**：

- `mz`：质荷比数组；`intensity`：强度数组；两数组等长、按索引一一对应；长度不一致时前端按较短者截断。
- 非数值元素按 `0` 处理；**有效数据点需 ≥ 2 个**，否则弹窗图区提示“未返回可绘制的质谱数据”。
- 兼容顶层直接给 `mz` + `intensity` 的写法。
- 弹窗谱图为**白底黑线棒状图**，与 analize.html 专业风格一致；原生 Canvas 绘制，无第三方依赖，窗口尺寸变化自动重绘。

**关闭弹窗**：点击右上角「×」、点击弹窗外的遮罩、或按 `Esc`。

### 错误响应

HTTP 非 2xx 或网络异常时，弹窗保持打开并在图区显示失败原因（优先 `detail`，否则 `HTTP <状态码>`）。

---

## 3. 谱库管理：新建 / 重命名 / 删除

> **后端现状**：以下三个接口**尚未实现**。当前前端把这套操作**完全在本地完成**（写入 `localStorage`，刷新后依然存在），同时会派发事件、调用回调（§6），便于后端接管。
> 后端就绪后，在 `saves.html` 的 `submitLibDialog()` / `deleteLib()` 内按注释标注的位置补上 fetch 即可，**前端渲染逻辑无需改动**。

### 3.1 新建谱库

- **接口地址**：`POST /api/library/create`
- **请求头**：`Content-Type: application/json`
- **请求体**：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `label` | string | 是 | 谱库名称；前端已限制长度 1~24 字符，并保证与现有库**不重名** |

```http
POST /api/library/create
Content-Type: application/json

{ "label": "黄酮类标准品谱库" }
```

- **响应 `200 OK`**：

```json
{ "code": 0, "message": "ok", "data": { "type": "lib_a1b2c3", "label": "黄酮类标准品谱库" } }
```

> **`data.type` 是必需项**：它是该库的唯一标识，后续 `list` / `import` / `rename` / `delete` 都会带上它。若后端另有 `id`，请一并返回，前端会原样保存。

### 3.2 重命名谱库

- **接口地址**：`POST /api/library/rename`
- **请求体**：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `type` | string | 是 | 目标谱库；**`ass` / `bitch` 必须拒绝**（建议 `403`） |
| `label` | string | 是 | 新名称 |

- **响应**：`{ "code": 0, "message": "ok", "data": { "type": "lib_a1b2c3", "label": "新名称" } }`
- 前端成功后同步更新：选框按钮文案、二级菜单「当前谱库」、列表头部的谱库标签。

### 3.3 删除谱库

- **接口地址**：`POST /api/library/delete`
- **请求体**：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `type` | string | 是 | 目标谱库；**`ass` / `bitch` 必须拒绝**（建议 `403`） |

- **响应**：`{ "code": 0, "message": "ok", "data": { "type": "lib_a1b2c3", "deleted": true } }`
- **语义**：删除该库及其**全部条目**（含 §4 导入的文件）。
- 前端成功后：从选框移除该库 → 清空该库的本地条目（`lcms.libItems.v1`）→ 若删的是当前库，自动选回 `LC-GC谱库` 并重新查询。

### 3.4 错误响应约定

| 场景 | 建议状态码 | 前端表现 |
|---|---|---|
| 名称为空 / 与其他库重名 | `400` | 底部橙色提示「谱库名称不能为空 / 已存在同名谱库」（前端本地已拦一道） |
| 试图重命名或删除内置库 | `403` | 界面层按钮已禁用；绕过时提示「内置谱库不可删除」 |
| 目标库不存在 | `404` | 提示失败原因（优先取响应体 `detail`） |

---

## 4. 导入本地文件到指定谱库

> **后端现状**：`POST /api/library/import` **尚未实现**。当前前端把用户选中的文件**只在本地登记**（文件名 / 大小 / 导入时间写入 `lcms.libItems.v1`）并立即在列表中显示，来源列标注「本地导入」。**文件二进制并未上传**，因此双击这类条目只会提示「待后端入库后方可查看详细质谱」。
> 后端就绪后，放开 `saves.html` 中 `importLocalFiles()` 内的注释块即可上传文件。

### 4.1 接口

- **接口地址**：`POST /api/library/import`
- **请求头**：`Content-Type: multipart/form-data`
- **表单字段**：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `type` | string | 是 | 目标谱库；**内置两库也允许导入**（被禁止的只是改名 / 删除） |
| `files` | File（可重复） | 是 | 待入库文件；用户可多选。前端已在文件选择器上限制扩展名：`.mzML .mzXML .mzlc .raw .csv .parquet .json .txt .mgf .ms` |

### 4.2 响应 `200 OK`

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "items": [
      {
        "id": "IMP000001",
        "name": "demo-sample",
        "file": "demo-sample.csv",
        "size": "25 B",
        "source": "本地导入",
        "imported_at": "2026/10/14 18:03:45"
      }
    ]
  }
}
```

- **重要约定**：前端拿到响应后会用 `data.items`（兼容 `data` 数组 / 裸数组 / `records`）**整体替换**该谱库的本地条目列表。因此这里请返回**该谱库当前的完整条目集合**，而不是仅本次新增的文件。
- 条目字段建议与 §1 列表条目保持一致（至少 `id` + `name`），额外字段会自动成为新列。
- `id` 必须稳定，入库完成后这些条目应能通过 §2 的 `POST /api/library/detail` 正常取到质谱。
- 前端还会在导入时派发 `saves:import-file` 事件（含 `{ type, library, count, files }`，见 §6），可用于传输进度提示。

### 4.3 错误响应

HTTP 非 2xx 时，前端底部弹出橙色提示「导入失败：<原因>」（优先取响应体 `detail`）。

---

## 5. `window.SAVES` 数据注入 / 控制接口

除默认的 HTTP 调用外，页面把能力挂在全局对象 **`window.SAVES`** 上，后端 / 外层 JS 可直接调用（用法与 analize.html 的 `window.LCMS` 一致）。所有入参均支持**普通 JS 对象**或 **base64 编码的 JSON 字符串**（内部自动解码）。

| 接口 | 说明 |
|---|---|
| `SAVES.setLibraryType(type)` | 切换谱库：内置 `'ass'` / `'bitch'`，或任一自建库的 `type`；同步选框高亮、刷新二级菜单并**自动重新查询** |
| `SAVES.search(keyword?)` | 触发查询；传参则使用该关键字并回填搜索框，不传则读取搜索框当前内容 |
| `SAVES.setList(payload)` | 跳过 HTTP，**直接渲染列表**。payload：`{ items: [], total? }` / `{ records: [] }` / 裸数组。渲染时仍会合并该库的本地导入条目 |
| `SAVES.setDetail(payload)` | **打开弹窗并绘制详细质谱**。payload：详情对象（含 `ms` 或 `spectrum`，或顶层 `mz`+`intensity`） |
| `SAVES.closeDetail()` | 关闭详情弹窗 |
| `SAVES.libraries()` | **读取当前谱库列表**（返回副本）：`[{ type, label, builtin }]`；`builtin=true` 的两个内置库不可重命名 / 删除 |
| `SAVES.importFiles(fileList)` | 向**当前谱库**导入本地文件；入参 `FileList` / `File[]` / 单个 `File`（对应 §4） |
| `SAVES.createLibrary(label?)` | 新建谱库；给 `label` 直接创建并选中，不给则只打开新建弹窗（对应 §3.1） |
| `SAVES.renameLibrary(label?)` | 重命名**当前**谱库；给 `label` 直接改名，不给则打开弹窗。内置库无效（对应 §3.2） |
| `SAVES.deleteLibrary(type?)` | 删除指定（省略则为当前）谱库。内置库无效（对应 §3.3） |

```js
// 示例：后端不使用约定的 REST 路径时，可自行取数后注入
SAVES.setList({
  items: [
    { id: 'X1', name: 'Caffeine', formula: 'C8H10N4O2', mw: 194.19 }
  ]
});

SAVES.setDetail({
  name: 'Caffeine',
  formula: 'C8H10N4O2',
  ms: { mz: [195.1, 138.1, 110.1], intensity: [100, 62, 28] }
});
```

---

## 6. 回调（页面 → 后端）

给 `SAVES` 上的属性赋函数即可；页面同时会在 `document` 上派发同名 CustomEvent，二选一使用。回调**不阻断**默认的 HTTP 请求（两者可并存）。

| 回调属性 | DOM 事件 | 触发时机 | 参数 / `event.detail` |
|---|---|---|---|
| `SAVES.onQuery` | `saves:query` | 发起列表查询时（加载 / 切换谱库 / 搜索） | `{ type: 'ass'\|'bitch', keyword: string }` |
| `SAVES.onSelect` | `saves:select` | **双击**某条质谱、请求详情前 | `{ type, ...条目全部字段 }`（含该条目的 `id`、`name` 等） |
| `SAVES.onImportFile` | `saves:import-file` | 选定谱库后导入本地文件时 | `{ type, library, count, files: [{ name, size }] }` |
| `SAVES.onCreateLibrary` | `saves:create-library` | 新建谱库成功后 | `{ type, label }` |
| `SAVES.onRenameLibrary` | `saves:rename-library` | 重命名谱库成功后 | `{ type, label, oldLabel }` |
| `SAVES.onDeleteLibrary` | `saves:delete-library` | 删除谱库成功后 | `{ type, label }` |

```js
// 示例：接管双击事件自行取数，再用 setDetail 注入
SAVES.onSelect = function (sel) {
  // sel = { type: 'ass', id: 'MBR000123', name: 'Caffeine', ... }
  fetch('/my/own/detail', { method: 'POST', body: JSON.stringify(sel) })
    .then(r => r.json())
    .then(d => SAVES.setDetail(d));
};
```

---

## 7. 关键 DOM 锚点

| id | 位置 |
|---|---|
| `btnBackHome` | 顶栏「返回首页」按钮（已链接 `index.html`） |
| `btnStartAnalyze` | 顶栏「开始分析」按钮（已链接 `analize.html`） |
| `.lib-opt[data-type]` | 谱库选框按钮（内置 2 个 + 自建 N 个，运行时由 JS 动态生成）；`.active` 表示选中，内置库带 `.lib-badge`「内置」徽标 |
| `libSubmenu` | 二级菜单容器，随当前谱库变化：导入本地文件 / 新建谱库 / 重命名 / 删除 |
| `importFileInput` | 隐藏的本地文件选择器（`multiple`，由「导入本地文件」按钮触发） |
| `libModal` | 谱库管理弹窗遮罩（新建 / 重命名 / 删除共用；`hidden` 属性 + `.show` 类控制显隐） |
| `libModalTitle` / `libDialogText` | 弹窗标题 / 说明文本区（删除模式显示红色警告） |
| `libNameField` / `libNameInput` | 库名输入区 / 输入框（重命名时预填原名） |
| `libModalOk` / `libModalCancel` / `libModalClose` | 弹窗「确定」/「取消」/「×」；删除模式下「确定」为红色 `.danger` |
| `toast` | 底部轻提示（`.show` 显示，附加 `.ok` / `.warn` 区分成功与告警） |
| `searchInput` | 搜索文本输入框 |
| `btnSearch` | 「搜索」按钮 |
| `libTag` | 列表头部的当前谱库名称标签 |
| `listCount` | 列表条目计数（共 N 条） |
| `tableWrap` | 近全屏宽的表格滚动容器 |
| `libHead` / `libBody` | 表头 `<thead>` / 表体 `<tbody>`（列由数据动态生成） |
| `listState` | 列表区 loading / 空态 / 错误遮罩 |
| `detailModal` | 详细质谱弹窗遮罩（`hidden` 属性 + `.show` 类控制显隐） |
| `detailClose` | 弹窗关闭按钮 |
| `detailTitle` | 弹窗标题（化合物名称） |
| `detailMeta` | 元信息卡网格 |
| `detailCanvas` | 详细质谱绘制画布 |
| `detailChartState` | 弹窗图区 loading / 错误提示 |

---

## 8. 附录

### 8.1 FastAPI 路由参考（示意）

后端在 `core/app/route` 下新增路由（前缀 `/api`，由 `main.py` 的 `include_router(..., prefix='/api')` 自动挂载）：

```python
from fastapi import APIRouter, File, Form, UploadFile, HTTPException
from pydantic import BaseModel
from typing import List

router = APIRouter(tags=["library"])

BUILTIN_TYPES = {"ass", "bitch"}      # 内置两库：禁止重命名 / 删除

class DetailRequest(BaseModel):
    type: str
    id: str

class CreateRequest(BaseModel):
    label: str

class RenameRequest(BaseModel):
    type: str
    label: str

class DeleteRequest(BaseModel):
    type: str

# 注意：一律用同步 def。若函数内部是阻塞式 IO / 重计算（如解析 mzML、画图、遍历大目录），
# 不要写成 async def —— 否则会占死 uvicorn 唯一的事件循环，把同期的页面跳转与静态资源
# 请求也一起拖住（实测可造成 5 秒以上的点击延迟）。
@router.get("/library/list")
def library_list(type: str, keyword: str = ""):
    items = []                # TODO: 依据 type 选择谱库，用 keyword 过滤
    return {"code": 0, "message": "ok", "data": {"total": len(items), "items": items}}

@router.post("/library/detail")
def library_detail(req: DetailRequest):
    data = {}                 # TODO: 返回条目元信息 + {"mz": [...], "intensity": [...]}
    return {"code": 0, "message": "ok", "data": data}

@router.post("/library/create")
def library_create(req: CreateRequest):
    # TODO: 落库，返回权威 type（前端会用它替换本地临时 type）
    return {"code": 0, "message": "ok", "data": {"type": "lib_xxx", "label": req.label}}

@router.post("/library/rename")
def library_rename(req: RenameRequest):
    if req.type in BUILTIN_TYPES:
        raise HTTPException(status_code=403, detail="内置谱库不可重命名")
    # TODO: 落库
    return {"code": 0, "message": "ok", "data": {"type": req.type, "label": req.label}}

@router.post("/library/delete")
def library_delete(req: DeleteRequest):
    if req.type in BUILTIN_TYPES:
        raise HTTPException(status_code=403, detail="内置谱库不可删除")
    # TODO: 连同该库的全部条目一并删除
    return {"code": 0, "message": "ok", "data": {"type": req.type, "deleted": True}}

@router.post("/library/import")
def library_import(type: str = Form(...), files: List[UploadFile] = File(...)):
    # TODO: 解析入库；返回该谱库「完整」条目集合（前端会整体替换本地列表）
    return {"code": 0, "message": "ok", "data": {"items": []}}
```

- 本地预览：仓库根目录启动服务后访问 `/HTML/template/saves.html`；通过 FastAPI 服务访问时可由后端补一条 `GET /saves` 的 `FileResponse`（与现有 `/`、`/upload` 写法一致）。
- Logo 为内嵌 base64（与 analize.html 同一份数据），无需额外静态资源路径。

### 8.2 前端本地兜底数据（后端接入前的“事实来源”）

§3 / §4 的接口接通之前，谱库定义与导入条目存在浏览器 `localStorage`；后端做数据迁移或对账时需要知道这两个键：

| 键 | 结构 | 说明 |
|---|---|---|
| `lcms.libs.v1` | `[{ "type": "libmv7y1zeo0x1n", "label": "测试谱库B" }]` | **仅存自建库**；内置两库不写入 |
| `lcms.libItems.v1` | `{ "<type>": [ { "id": "L1791972225889", "name": "demo-sample", "file": "demo-sample.csv", "size": "25 B", "source": "本地导入", "imported_at": "2026/10/14 18:03:45" } ] }` | 按谱库 `type` 分组的本地导入条目**元数据**（不含文件内容） |

- 页面初始化时会丢弃 `lcms.libItems.v1` 中**所属谱库已不存在**的残留条目。
- 列表渲染规则：**列表 = `GET /api/library/list` 返回的 `items` + 该库的本地导入条目**；若 `list` 请求失败但该库存在本地条目，则仍展示这些本地条目，否则显示错误遮罩。
- 删除谱库时前端会同步清除 `lcms.libItems.v1` 中该库的数据；后端接通后请以服务端为准。
