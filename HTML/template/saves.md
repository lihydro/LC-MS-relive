# saves.html 预留接口说明

质谱谱库查询页面：`HTML/template/saves.html`，视觉风格与同目录 [analize.html](file:///e:/LH_ohyear/LC-MS-relive/HTML/template/analize.html) 完全统一（同款粒子背景、带 logo 与模型名称的顶栏、青蓝色半透明卡片）。

- 本页面**只改动 saves.html**，不修改主程序；后端按本文档实现两个 HTTP 接口即可联通。
- 所有请求使用**相对路径**（由后端同域部署 / 反向代理），未硬编码域名，CORS 已由主程序全局放开。
- 页面加载后会**自动发起一次默认查询**（`type=ass`、空关键字）。

---

## 0. 谱库类型（两个选框 → 后端取值）

页面顶部为**互斥单选**的两个选框，其显示文案与提交给后端的值固定如下：

| 选框文案 | 提交给后端的值 `type` | 默认 |
|---|---|---|
| LC-GC谱库 | `ass` | ✅ 选中 |
| 单质谱谱库 | `bitch` | |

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

## 3. `window.SAVES` 数据注入 / 控制接口

除默认的 HTTP 调用外，页面把能力挂在全局对象 **`window.SAVES`** 上，后端 / 外层 JS 可直接调用（用法与 analize.html 的 `window.LCMS` 一致）。所有入参均支持**普通 JS 对象**或 **base64 编码的 JSON 字符串**（内部自动解码）。

| 接口 | 说明 |
|---|---|
| `SAVES.setLibraryType(type)` | 切换谱库：`'ass'` / `'bitch'`；同步选框高亮并**自动重新查询** |
| `SAVES.search(keyword?)` | 触发查询；传参则使用该关键字并回填搜索框，不传则读取搜索框当前内容 |
| `SAVES.setList(payload)` | 跳过 HTTP，**直接渲染列表**。payload：`{ items: [], total? }` / `{ records: [] }` / 裸数组 |
| `SAVES.setDetail(payload)` | **打开弹窗并绘制详细质谱**。payload：详情对象（含 `ms` 或 `spectrum`，或顶层 `mz`+`intensity`） |
| `SAVES.closeDetail()` | 关闭详情弹窗 |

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

## 4. 回调（页面 → 后端）

给 `SAVES` 上的属性赋函数即可；页面同时会在 `document` 上派发同名 CustomEvent，二选一使用。回调**不阻断**默认的 HTTP 请求（两者可并存）。

| 回调属性 | DOM 事件 | 触发时机 | 参数 / `event.detail` |
|---|---|---|---|
| `SAVES.onQuery` | `saves:query` | 发起列表查询时（加载 / 切换谱库 / 搜索） | `{ type: 'ass'\|'bitch', keyword: string }` |
| `SAVES.onSelect` | `saves:select` | **双击**某条质谱、请求详情前 | `{ type, ...条目全部字段 }`（含该条目的 `id`、`name` 等） |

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

## 5. 关键 DOM 锚点

| id | 位置 |
|---|---|
| `btnBackHome` | 顶栏「返回首页」按钮（已链接 `index.html`） |
| `btnStartAnalyze` | 顶栏「开始分析」按钮（已链接 `analize.html`） |
| `.lib-opt[data-type]` | 两个谱库选框按钮（`ass` / `bitch`，`.active` 表示选中） |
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

## 6. 附录：FastAPI 接入参考（示意）

后端在 `core/app/route` 下新增路由（前缀 `/api`，由 `main.py` 的 `include_router(..., prefix='/api')` 自动挂载）：

```python
from fastapi import APIRouter
from pydantic import BaseModel
from typing import Optional, List

router = APIRouter(tags=["library"])

class DetailRequest(BaseModel):
    type: str                 # 'ass' | 'bitch'
    id: str

@router.get("/library/list")
async def library_list(type: str, keyword: str = ""):
    items = []                # TODO: 依据 type 选择谱库，用 keyword 过滤
    return {"code": 0, "message": "ok", "data": {"total": len(items), "items": items}}

@router.post("/library/detail")
async def library_detail(req: DetailRequest):
    data = {}                 # TODO: 返回条目元信息 + {"mz": [...], "intensity": [...]}
    return {"code": 0, "message": "ok", "data": data}
```

- 本地预览：仓库根目录启动服务后访问 `/HTML/template/saves.html`；通过 FastAPI 服务访问时可由后端补一条 `GET /saves` 的 `FileResponse`（与现有 `/`、`/upload` 写法一致）。
- Logo 为内嵌 base64（与 analize.html 同一份数据），无需额外静态资源路径。
