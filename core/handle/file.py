import uuid
import shutil
from pathlib import Path

from fastapi import APIRouter, File, UploadFile, HTTPException, Form
from fastapi.responses import FileResponse

# 上传目录：项目根/uploads
BASE_DIR = Path(__file__).resolve().parent.parent.parent
UPLOAD_DIR = BASE_DIR / "file" / "uploaded"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_EXT = {".txt", ".xlsx", ".csv", ".mzml", ".raw", ".zip"}
MAX_SIZE = 1 * 1024 * 1024 * 1024  # 1GB

router = APIRouter()


@router.post("/upload/")
async def upload_file(
    file: UploadFile = File(...),
    remark: str = Form(""),
):
    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(status_code=400, detail="不支持的文件类型")
    if file.size and file.size > MAX_SIZE:
        raise HTTPException(status_code=400, detail="文件大小超过限制")
    file_path = UPLOAD_DIR / f"{uuid.uuid4().hex}{ext}"
    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)
    return {"filename": file.filename, "path": str(file_path), "remark": remark}

@router.get("/download/{filename}")
async def download_file(filename: str):
    file_path = UPLOAD_DIR / filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="文件不存在")
    return FileResponse(file_path)