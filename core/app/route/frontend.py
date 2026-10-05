from fastapi import APIRouter
from pydantic import BaseModel
from typing import Optional, Dict, Any

router = APIRouter(tags=["frontend"])


class AnalysisRequest(BaseModel):
    file_name: Optional[str] = None
    options: Optional[Dict[str, Any]] = None


@router.get("/health", summary="健康检查")
async def health():
    return {"status": "ok", "service": "lc-ms-api"}


@router.post("/analysis/upload", summary="上传 mzML 并开始分析（预留）")
async def start_analysis(req: AnalysisRequest):
    return {
        "code": 0,
        "message": "接口预留：分析任务已接收",
        "data": {"file_name": req.file_name, "task_id": "demo-001"},
    }


@router.get("/database/list", summary="获取数据库列表（预留）")
async def list_database():
    return {
        "code": 0,
        "message": "接口预留：返回数据库列表",
        "data": [],
    }


@router.get("/help", summary="帮助信息（预留）")
async def help_info():
    return {
        "code": 0,
        "message": "接口预留：帮助页面内容",
        "data": {"title": "使用说明", "content": ""},
    }
