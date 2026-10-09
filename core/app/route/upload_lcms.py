"""
上传 LC-MS / 纯 MS 谱图文件：根据用户 IP 分子目录，生成 uuid 重命名，写 manifest.json 记录
原始文件名 / 上传时间 / IP / remark / type_category 等，形成一个可通过目录遍历读取的"小数据库"。

存储结构（题目要求）：
  file/upload/
    <IP_sanitized>/                     例如 127_0_0_1
      LC_MS/                            液质联用谱上传时
        mzml/<uuid>.mzML                其他后缀同理（raw -> raw/ csv -> csv/ ...）
        raw/<uuid>.raw
      MS/                               纯质谱上传时
        csv/<uuid>.csv
        parquet/<uuid>.parquet
      manifest.json                     该 IP 下所有上传记录:
                                        [{uuid, original_name, ext, size, uploaded_at,
                                          remark, type_category, stored_relpath, ...}]
"""
import os
import sys
import uuid
import json
import time
import shutil
import re
from datetime import datetime
from pathlib import Path
from typing import Optional, Any, List, Dict

from fastapi import APIRouter, File, UploadFile, HTTPException, Form, Request

BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent   # project root
UPLOAD_ROOT = BASE_DIR / "file" / "upload"
UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)

# 纯 MS 默认允许 .csv / .parquet；LC-MS 允许 .mzml / .raw
# 其余 .txt / .xlsx / .xls / .zip / .json 作为通用附件保留（不分析但可存）
ALLOWED_EXT = {".txt", ".xlsx", ".xls", ".csv", ".mzml", ".raw", ".zip", ".json", ".parquet"}
MAX_SIZE = 2 * 1024 * 1024 * 1024   # 2GB

# 用户可读的"上传类型"字符串（前端会在 fetch 时作为 type= 字段传）
# 注意：LC_MS / MS 是前端 JS 变量名，与存储目录名一致，别改。
VALID_TYPE_CATEGORIES = {"LC_MS", "MS"}
# 没有传 type 时的兜底映射（根据扩展名猜）— 保证旧调用方式不崩
_EXT_GUESS_TYPE = {
    ".mzml": "LC_MS",
    ".raw":  "LC_MS",
    ".csv":     "MS",
    ".parquet": "MS",
}

router = APIRouter(tags=["upload-lcms"])


def normalize_type_category(raw: Any) -> str:
    """把前端传来的 type（或 remark 里的关键词）规整成 'LC_MS' | 'MS'；兜底按扩展名猜。"""
    s = str(raw or "").strip()
    # 1) 直接命中英文枚举
    up = s.upper().replace("-", "_")
    if up in VALID_TYPE_CATEGORIES:
        return up
    # 2) 中文关键词
    if "纯" in s and ("质谱" in s or "MS" in up):
        return "MS"
    if ("液质" in s) or ("液相" in s and "质谱" in s) or ("LCMS" in up) or ("LC-MS" in s):
        return "LC_MS"
    # 3) 老 remark：UPLOAD_TYPES.lcms.remark == "液质联用谱图" / ms.remark == "单质谱"
    if s == "液质联用谱图": return "LC_MS"
    if s == "单质谱":         return "MS"
    return ""


def ext_category(ext: str) -> str:
    """以扩展名（去掉点，小写）作为子目录名：.mzML -> mzml"""
    ext = (ext or "").lower().lstrip(".")
    return ext or "bin"


def sanitize_ip(ip: str) -> str:
    """把 IP 里所有非 [0-9A-Za-z-] 的字符替换成 '_'，作为合法子目录名。
    IPv4 如 127.0.0.1 -> 127_0_0_1；
    IPv6 中 ':' 等也会被转成下划线；'unknown' 用 'unknown_ip' 兜底。"""
    if ip is None or not str(ip).strip():
        return "unknown_ip"
    return re.sub(r"[^0-9A-Za-z-]+", "_", str(ip).strip()).strip("_") or "unknown_ip"


def get_client_ip(request: Request) -> str:
    """优先取 X-Forwarded-For 头（经反代时），否则取 request.client.host。"""
    if request is None:
        return "unknown_ip"
    xf = request.headers.get("x-forwarded-for") or request.headers.get("X-Forwarded-For")
    if xf:
        ip = xf.split(",")[0].strip()
        if ip:
            return ip
    try:
        if request.client and request.client.host:
            return request.client.host
    except Exception:
        pass
    return "unknown_ip"


def ip_dir(ip: str) -> Path:
    return UPLOAD_ROOT / sanitize_ip(ip)


def manifest_path_for(ip: str) -> Path:
    return ip_dir(ip) / "manifest.json"


def _read_manifest(path: Path) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return data
        return []
    except Exception:
        return []


def _write_manifest(path: Path, entries: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)   # 原子替换，避免并发半写坏 json


def list_manifest_for_ip(ip: str, sort_desc_by_time: bool = True) -> List[Dict[str, Any]]:
    """读取单个 IP 的 manifest；默认按上传时间降序（最近的在前，前端优先渲染）。"""
    entries = _read_manifest(manifest_path_for(ip))
    if sort_desc_by_time:
        entries.sort(key=lambda e: e.get("uploaded_ts", 0.0), reverse=True)
    return entries


def list_all_manifests(sort_desc_by_time: bool = True) -> List[Dict[str, Any]]:
    """遍历整个 UPLOAD_ROOT 下所有 <ip>/manifest.json，合并返回。"""
    all_entries: List[Dict[str, Any]] = []
    if not UPLOAD_ROOT.is_dir():
        return all_entries
    for child in UPLOAD_ROOT.iterdir():
        if not child.is_dir():
            continue
        mf = child / "manifest.json"
        if mf.is_file():
            for e in _read_manifest(mf):
                e.setdefault("ip_sanitized", child.name)
                all_entries.append(e)
    if sort_desc_by_time:
        all_entries.sort(key=lambda e: e.get("uploaded_ts", 0.0), reverse=True)
    return all_entries


def resolve_file_path(entry: Dict[str, Any]) -> Optional[str]:
    """根据 manifest 的一条记录，解析出绝对路径（按条目里存的 stored_relpath）。"""
    rel = entry.get("stored_relpath")
    if rel:
        abs_p = (UPLOAD_ROOT / rel).resolve()
        try:
            abs_p.relative_to(UPLOAD_ROOT.resolve())
        except ValueError:
            return None
        if abs_p.is_file():
            return str(abs_p)
    # 兜底：老格式（没有 stored_relpath）按旧规则拼（兼容旧数据）
    ip_s = entry.get("ip_sanitized") or sanitize_ip(entry.get("client_ip", "unknown_ip"))
    cat = entry.get("ext_category") or ext_category(entry.get("ext", ""))
    # 新存储结构：<IP>/<type_category>/<ext>/<uuid>.<ext>；若 type 为空则回退旧结构 <IP>/<ext>/...
    tc = entry.get("type_category")
    guess = None
    if tc in VALID_TYPE_CATEGORIES:
        guess = UPLOAD_ROOT / ip_s / tc / cat / f"{entry.get('uuid')}{entry.get('ext','')}"
        if guess.is_file():
            return str(guess)
    guess = UPLOAD_ROOT / ip_s / cat / f"{entry.get('uuid')}{entry.get('ext','')}"
    return str(guess) if guess.is_file() else None


# ---------------------------------------------------------------------------
# FastAPI 路由
# ---------------------------------------------------------------------------

@router.post("/upload/", summary="上传文件（按 IP 分子目录，uuid 重命名；type=LC_MS|MS 决定第二层子目录）")
async def upload_lcms_file(
    request: Request,
    file: UploadFile = File(...),
    remark: str = Form(""),
    type: Optional[str] = Form(None),   # 新前端会传 LC_MS | MS；旧调用方不传会走 remark+扩展名猜
):
    original_name = file.filename or ""
    if not original_name:
        raise HTTPException(status_code=400, detail="文件名不能为空")
    ext = Path(original_name).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的文件类型: {ext!r}；允许: {sorted(ALLOWED_EXT)}",
        )

    # 类型推断优先级：显式 type= > remark 关键词 > 扩展名猜
    type_category = normalize_type_category(type)
    if not type_category:
        type_category = normalize_type_category(remark)
    if not type_category:
        type_category = _EXT_GUESS_TYPE.get(ext, "")

    client_ip = get_client_ip(request)
    file_uuid = str(uuid.uuid4())
    ext_cat = ext_category(ext)

    # 构造存储路径：<ip>/[LC_MS|MS]/<ext>/<uuid>.<ext>（type 为空时按旧结构 <ip>/<ext>/... 兜底）
    if type_category in VALID_TYPE_CATEGORIES:
        target_dir = ip_dir(client_ip) / type_category / ext_cat
    else:
        target_dir = ip_dir(client_ip) / ext_cat
    target_dir.mkdir(parents=True, exist_ok=True)
    target_file = target_dir / f"{file_uuid}{ext}"

    # 流式读 + 统计 size（file.size 在某些客户端为 None）
    size_total = 0
    tmp_path = target_file.with_suffix(target_file.suffix + ".part")
    try:
        with open(tmp_path, "wb") as buffer:
            while True:
                chunk = await file.read(1024 * 1024)   # 1MB 分块
                if not chunk:
                    break
                size_total += len(chunk)
                if size_total > MAX_SIZE:
                    raise HTTPException(status_code=400, detail="文件超过 2GB 上限")
                buffer.write(chunk)
        os.replace(tmp_path, target_file)
    finally:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass

    # 写 manifest（追加 type_category 字段作为 viewer 判别的真源）
    ts = time.time()
    stored_relpath = os.path.relpath(target_file, UPLOAD_ROOT).replace(os.sep, "/")
    entry: Dict[str, Any] = {
        "uuid": file_uuid,
        "original_name": original_name,
        "ext": ext,
        "ext_category": ext_cat,
        "type_category": type_category or None,
        "size_bytes": size_total,
        "uploaded_ts": round(ts, 6),
        "uploaded_at": datetime.fromtimestamp(ts).isoformat(timespec="seconds"),
        "client_ip": client_ip,
        "ip_sanitized": sanitize_ip(client_ip),
        "remark": str(remark or ""),
        "stored_relpath": stored_relpath,
    }

    mf = manifest_path_for(client_ip)
    entries = _read_manifest(mf)
    entries.append(entry)
    _write_manifest(mf, entries)

    entry_out = dict(entry)
    entry_out["file_path"] = os.path.normpath(str(target_file.resolve()))

    return {
        "code": 0,
        "message": "上传成功",
        "data": entry_out,
    }
