from pathlib import Path
from fastapi import FastAPI, Query, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, RedirectResponse, Response
from core.app.route import (
    api_router,
    compare_router,
    file_router,
    upload_lcms_router,
    viewer_lcms_router,
)

BASE_DIR = Path(__file__).resolve().parent.parent.parent
TEMPLATE_DIR = BASE_DIR / "HTML" / "template"
TEMP_DIR = BASE_DIR / "temp"
TEMP_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api")
# file_router 中老的 /api/upload/ 与 upload_lcms_router 路由同名冲突时：
# 先注册 upload_lcms_router，让它优先响应 analize.html 中 fetch('/api/upload/')。
# file_router 的 upload 目前仍保留但挂到 /api/legacy/ 避免冲突（历史兼容）。
app.include_router(upload_lcms_router, prefix="/api")
app.include_router(viewer_lcms_router, prefix="/api")
app.include_router(compare_router, prefix="/api")
app.include_router(file_router, prefix="/api/legacy")

app.mount("/static", StaticFiles(directory=str(TEMPLATE_DIR)), name="static")
app.mount("/static-temp", StaticFiles(directory=str(TEMP_DIR)), name="static-temp")
# 教程页（teach/*.html）用到的真实界面截图 / 谱图图片
app.mount("/teach/assets", StaticFiles(directory=str(TEMPLATE_DIR / "teach" / "assets")), name="teach-assets")


def _template_resp(name: str) -> FileResponse:
    """统一读取 TEMPLATE_DIR 下的 HTML 文件，避免四处写重复路径。"""
    return FileResponse(str(TEMPLATE_DIR / name), headers={"Cache-Control": "no-cache"})


@app.get("/")
async def root():
    return _template_resp("index.html")


@app.get("/index")
async def index_page_short():
    return RedirectResponse(url="/", status_code=307)


@app.get("/index.html")
async def index_page_html():
    return RedirectResponse(url="/", status_code=307)


@app.get("/analize")
async def analize_page():
    return _template_resp("analize.html")


@app.get("/analize.html")
async def analize_page_html():
    # 兼容老链接：.html 后缀 → 307 跳转到无后缀路由
    return RedirectResponse(url="/analize", status_code=307)


@app.get("/saves")
async def saves_page():
    return _template_resp("saves.html")


@app.get("/saves.html")
async def saves_page_html():
    return RedirectResponse(url="/saves", status_code=307)


@app.get("/upload")
async def upload_page():
    return _template_resp("upload.html")


@app.get("/upload.html")
async def upload_page_html():
    return RedirectResponse(url="/upload", status_code=307)


@app.get("/teach_menu")
async def teach_menu_page():
    return _template_resp("teach_menu.html")


@app.get("/teach_menu.html")
async def teach_menu_page_html():
    # 兼容老链接：.html 后缀 → 307 跳转到无后缀路由
    return RedirectResponse(url="/teach_menu", status_code=307)


# teach/ 子目录下的教程页：仅放行白名单内的文件，避免任意文件读取
TEACH_PAGES = {
    "teach_aboutus.html",
    "teach_howtocheck.html",
    "teach_techniquelearncheck.html",
    "teach_managedata.html",
    "teach_trainyourself.html",
    "teach_usage.html",
}


@app.get("/teach/{filename}")
async def teach_page(filename: str):
    if filename not in TEACH_PAGES:
        raise HTTPException(status_code=404, detail=f"未找到教程页面 {filename!r}")
    return _template_resp(f"teach/{filename}")


@app.get("/redirect")
async def redirect_to_page(
    target: str = Query(..., pattern=r"^(index|analize|saves|upload)$"),
):
    """
    通用跳转接口（演示 FastAPI 内部程序化跳转）。
    用法：
        GET /redirect?target=analize    → 307 → /analize
        GET /redirect?target=saves      → 307 → /saves
    用 status_code=307 比 302 更稳：保留原请求方法、不被浏览器缓存。
    """
    url_map = {
        "index":   "/",
        "analize": "/analize",
        "saves":   "/saves",
        "upload":  "/upload",
    }
    return RedirectResponse(url=url_map[target], status_code=307)


@app.get("/healthz")
async def healthz():
    return {"ok": True, "templates_dir": str(TEMPLATE_DIR)}
