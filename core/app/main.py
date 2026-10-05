from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from core.app.route import api_router, file_router

BASE_DIR = Path(__file__).resolve().parent.parent.parent
TEMPLATE_DIR = BASE_DIR / "HTML" / "template"

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api")
app.include_router(file_router, prefix="/api")

app.mount("/static", StaticFiles(directory=str(TEMPLATE_DIR)), name="static")


@app.get("/")
async def root():
    return FileResponse(str(TEMPLATE_DIR / "index.html"))


@app.get("/upload")
async def upload_page():
    return FileResponse(str(TEMPLATE_DIR / "upload.html"))