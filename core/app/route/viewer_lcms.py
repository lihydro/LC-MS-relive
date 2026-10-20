"""
LC-MS 上传文件的"小数据库"浏览 + 分析画图 API。
功能：
  1) 列出 <client_ip> 下所有历史上传（前端可用下拉切换 / 最近的默认选中）
  2) 给出选定 uuid 文件的 LC 峰分析结果（保留时间列表，供 <select> 使用）
  3) 按需画 LC 图 / 指定峰的 MS 图
  4) 图片缓存清理（长时间不活动清理 png，保留目录 & 源文件 & manifest）
  5) 纯 MS（csv/parquet）直接画单张 MS 图：/plot/ms 无需 peak_n / peak_ms1_index
  6) 通过 /files/... 静态路由把 png 返回给前端 <img> 标签
"""
import os
import sys
import time
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple

import numpy as np
import pandas as pd

from fastapi import APIRouter, HTTPException, Request, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel

BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent   # project root
TOOL_DIR = BASE_DIR / "tool"
TEMP_DIR = BASE_DIR / "temp"

if str(TOOL_DIR) not in sys.path:
    sys.path.insert(0, str(TOOL_DIR))
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from core.app.route.upload_lcms import (
    ALLOWED_EXT,
    VALID_TYPE_CATEGORIES,
    get_client_ip,
    list_all_manifests,
    list_manifest_for_ip,
    resolve_file_path,
    sanitize_ip,
    UPLOAD_ROOT,
)
from view_lc_ms_from_mzml import (
    build_lc_out_dirs,
    plot_lc_tic_raw,
    plot_ms_spectrum_like_msp,
    cleanup_idle_images,
    _infer_out_root_from_mzml_path,
)
from view_ms_from_pqt import (
    read_parquet_back,
    plot as plot_pqt_ms,
)
from core.DFOO import get_or_load_file

router = APIRouter(tags=["viewer-lcms"])


# ---------------------------------------------------------------------------
# 公共工具
# ---------------------------------------------------------------------------

DEFAULT_IDLE_MINUTES = 30.0

# 扩展名白名单（更粗一点：LC-MS(mzml/raw) 走 analyze_mzml；纯 MS(csv/parquet) 走 plot_pqt_ms
LCMS_EXTS = {".mzml", ".raw"}
PURE_MS_EXTS = {".csv", ".parquet"}


def _entry_uuid_to_file(entry_uuid: str, scope_client_ip: Optional[str]) -> Tuple[Dict[str, Any], str]:
    """根据 entry_uuid 找到对应上传条目 + 本地文件路径。
    scope_client_ip 不为 None 时：限定只能在该 IP 的上传记录里查找（前端默认隔离）；
    scope_client_ip 为 None 时：全量搜索（兼容跨 IP 回看时显式传 scope=all，受 Query 限制）。"""
    if scope_client_ip is None:
        entries = list_all_manifests(sort_desc_by_time=True)
    else:
        entries = list_manifest_for_ip(scope_client_ip, sort_desc_by_time=True)
    found = None
    for e in entries:
        if e.get("uuid") == entry_uuid:
            found = e
            break
    if found is None:
        raise HTTPException(status_code=404, detail=f"未找到记录 uuid={entry_uuid!r}")
    fp = resolve_file_path(found)
    if not fp or not os.path.isfile(fp):
        raise HTTPException(status_code=404, detail=f"记录 {entry_uuid!r} 对应的源文件已丢失")
    # 仅允许"会分析/画图"的扩展名：LC-MS 相关扩展名（其他 .zip/.txt 等拒绝）
    ext = (found.get("ext") or "").lower()
    if ext not in LCMS_EXTS and ext not in PURE_MS_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"仅支持分析/画图 LC-MS(.mzml/.raw) 或纯 MS(.csv/.parquet)；此文件扩展名={ext!r}",
        )
    return found, fp


def _scope_to_client_ip(scope: str, request: Request) -> Optional[str]:
    scope = (scope or "me").lower()
    if scope == "me":
        return get_client_ip(request)
    if scope == "all":
        return None   # 允许跨 IP 回看
    # 直接传了 sanitize_ip 的字符串（方便 debug）
    return scope or None


def _read_uploaded_ms_df(file_path: str, entry: Dict[str, Any]) -> pd.DataFrame:
    """读上传的纯 MS 文件（csv 或 parquet）统一转为 view_ms_from_pqt.plot 需要的 1 行 DataFrame。
    返回 DataFrame 必含列 mz_list、ms_relative_intensity_list（都是 np.float32 1D 数组）。
    兼容两种格式：
      1) 长表 (n 行 2 列)：列名允许 mz|mz_list|mass|m/z 与 intensity|intensities|ri|relative_intensity|ms_relative_intensity_list
      2) 单行编码格式：view_ms_from_pqt.read_parquet_back 读出来的 pqt（每列 cell 内直接是 np array 或 bytes）
    """
    ext = (Path(file_path).suffix or "").lower()
    if ext == ".parquet":
        df = read_parquet_back(file_path)
    elif ext == ".csv":
        df = pd.read_csv(file_path)
    else:
        raise ValueError(f"不支持的纯 MS 文件扩展名={ext!r}")
    if df is None or len(df) == 0:
        raise ValueError("纯 MS 文件没有峰数据")

    # 已符合单行编码格式：直接返回
    if "mz_list" in df.columns and "ms_relative_intensity_list" in df.columns and df.shape[0] >= 1:
        row0 = df.iloc[0]
        sample_mz = row0["mz_list"]
        if isinstance(sample_mz, (list, tuple, np.ndarray, bytes, bytearray)):
            return df

    # --- 否则尝试按长表（两列）方式解析 ---
    def _first_col_like(cols, candidates_lower):
        for c in cols:
            if str(c).lower() in candidates_lower:
                return c
        return None

    col_mz = _first_col_like(df.columns, {"mz", "mz_list", "mass", "m/z"})
    col_int = _first_col_like(df.columns, {
        "ms_relative_intensity_list", "intensity", "intensities",
        "ri", "relative_intensity", "intensity_list",
    })
    if col_mz is None or col_int is None:
        raise ValueError(
            f"纯 MS 文件需至少含 (mz|mz_list) + (intensity|ms_relative_intensity_list)；实际列={list(df.columns)}")

    raw_mz_series = df[col_mz]
    raw_int_series = df[col_int]
    # 如果每行元素已经是 array/bytes/容器（单行），取第 0 行；否则按多行展开
    v0 = raw_mz_series.iloc[0] if len(raw_mz_series) else None
    if isinstance(v0, (list, tuple, np.ndarray, bytes, bytearray)):
        mz_raw = v0
        ri_raw = raw_int_series.iloc[0]
        if isinstance(mz_raw, (bytes, bytearray)):
            mz_arr = np.frombuffer(mz_raw, dtype=np.float32).reshape(-1)
        else:
            mz_arr = np.asarray(mz_raw, dtype=np.float32).reshape(-1)
        if isinstance(ri_raw, (bytes, bytearray)):
            ri_arr = np.frombuffer(ri_raw, dtype=np.float32).reshape(-1)
        else:
            ri_arr = np.asarray(ri_raw, dtype=np.float32).reshape(-1)
    else:
        mz_arr = np.asarray(raw_mz_series, dtype=np.float32).reshape(-1)
        ri_arr = np.asarray(raw_int_series, dtype=np.float32).reshape(-1)

    if len(mz_arr) != len(ri_arr):
        raise ValueError(f"纯 MS 文件 mz / intensity 长度不一致: mz={len(mz_arr)} int={len(ri_arr)}")
    if len(mz_arr) == 0:
        raise ValueError("纯 MS 文件没有峰")
    ymax = float(np.nanmax(ri_arr)) if len(ri_arr) else 0.0
    if ymax > 0:
        ri_arr = ri_arr * (100.0 / ymax)
    out_df = pd.DataFrame([{
        "mz_list": np.asarray(mz_arr, dtype=np.float32),
        "ms_relative_intensity_list": np.asarray(ri_arr, dtype=np.float32),
    }])
    return out_df


def _plot_pure_ms_png(df: pd.DataFrame, entry: Dict[str, Any], overwrite: bool = False) -> str:
    """把 1 行 DataFrame 通过 view_ms_from_pqt.plot 画 png。
    存储路径约定（与题目要求的 out_root 规则一致，便于 cleanup_idle_images 一起清理）：
      temp/upload/MS_spectrum/MS/<uuid>.png
    """
    uuid = entry["uuid"]
    out_root = os.path.normpath(os.path.join(TEMP_DIR, "upload", "MS_spectrum"))
    png_dir = os.path.normpath(os.path.join(out_root, "MS"))
    Path(png_dir).mkdir(parents=True, exist_ok=True)
    save_path = os.path.normpath(os.path.join(png_dir, f"{uuid}.png"))
    if (not overwrite) and Path(save_path).is_file():
        return save_path
    title_extra = None
    orig = entry.get("original_name")
    if orig:
        title_extra = f"Uploaded MS · {orig}"
    save_path = plot_pqt_ms(
        df=df,
        save_path=save_path,
        show=False,
        manifest_row=None,
        dataset_name=None,
        uuid=uuid,
        title_extra=title_extra,
    )
    return save_path


# ---------------------------------------------------------------------------
# DFOO / DFML：读一次、缓存复用（反复切换同一批文件时不再重复读取 mzML）
# ---------------------------------------------------------------------------

def _get_or_load_dfoo(entry: Dict[str, Any], fp: str,
                      peak_window_size: int = 57,
                      max_peaks: Optional[int] = None):
    """取该上传文件对应的 DFOO：命中 DFML 缓存则直接返回，否则读取新文件并入列。"""
    d = get_or_load_file(fp, uuid=entry.get("uuid"),
                         peak_window_size=peak_window_size, max_peaks=max_peaks)
    if not len(d.data["LC"]["tick"]):
        raise HTTPException(status_code=500,
                            detail=f"文件解析失败或无可用的 LC-MS 数据：{entry.get('uuid')}")
    return d


def _build_analyze_info(d, entry: Dict[str, Any]) -> Dict[str, Any]:
    """由已读入的 DFOO 构造 /analyze 返回结构（字段与旧 analyze_mzml 输出一致）。"""
    tick, tic, peak_rt, peak_idx = d.get_lc_data()
    peaks = []
    for n_1based, (pk_idx, rt) in enumerate(zip(peak_idx, peak_rt), start=1):
        rel = float(tic[pk_idx]) if pk_idx < len(tic) else 0.0
        peaks.append({
            "n": n_1based,
            "peak_ms1_index": int(pk_idx),
            "rt_min": round(float(rt), 6),
            "tic_relative": round(rel, 6),
            "label": f"{rt:.2f} min  (idx {int(pk_idx)})  TIC {rel * 100:.1f}%",
        })
    return {
        "mzml_path": d.file_path,
        "uuid": d.uuid,
        "n_ms1": int(len(tick)),
        "rt_range_min": round(float(tick[0]), 6) if len(tick) else None,
        "rt_range_max": round(float(tick[-1]), 6) if len(tick) else None,
        "tic_max_relative": 1.0,
        "peaks": peaks,
        "n_peaks": len(peaks),
        "out_root_infer": _infer_out_root_from_mzml_path(d.file_path),
        "type_category": "LC_MS",
        "original_name": entry.get("original_name"),
        "entry": entry,
    }


def _plot_lc_from_dfoo(d, uuid: str, overwrite: bool = False) -> str:
    """用 DFOO 中已加载的数据画 LC TIC 图（不重新读取 mzML），返回 png 路径。"""
    _, lc_dir, _ = build_lc_out_dirs(d.file_path, uuid=uuid)
    lc_png = os.path.normpath(os.path.join(lc_dir, f"{uuid}.png"))
    if (not overwrite) and os.path.isfile(lc_png) and os.path.getsize(lc_png) > 0:
        return lc_png
    tick, tic, peak_rt, peak_idx = d.get_lc_data()
    return plot_lc_tic_raw(tick, tic, save_path=lc_png, uuid=uuid,
                           peak_rt_min=peak_rt, peak_idx=peak_idx)


def _plot_ms_from_dfoo(d, spectrum_index: int, uuid: str, peak_n: Optional[int] = None,
                       threshold_ratio: float = 0.02, overwrite: bool = False) -> str:
    """用 DFOO 中已加载的 MS1 谱画指定下标的质谱图（不重新读取 mzML），返回 png 路径。"""
    _, _, ms_dir = build_lc_out_dirs(d.file_path, uuid=uuid)
    if peak_n is not None and int(peak_n) >= 1:
        fname = f"{uuid}-{int(peak_n)}.png"
    else:
        fname = f"{uuid}-ms1idx-{int(spectrum_index)}.png"
    ms_png = os.path.normpath(os.path.join(ms_dir, fname))
    if (not overwrite) and os.path.isfile(ms_png) and os.path.getsize(ms_png) > 0:
        return ms_png
    spec = d.get_spectrum_by_index(int(spectrum_index))
    if spec is None:
        raise HTTPException(status_code=400, detail=f"质谱下标越界：{spectrum_index}")
    return plot_ms_spectrum_like_msp(
        mz=spec["mz"], intensity_raw=spec["intensity"],
        save_path=ms_png, rt_min=float(spec["rt_min"]),
        peak_ms1_index=int(spectrum_index), uuid=uuid, peak_n=peak_n,
        precursor_mz=None, threshold_ratio=float(threshold_ratio),
    )


def _temp_png_url(png_path: str) -> str:
    """把 temp/ 下的 png 绝对路径转成前端可直接 <img src> 的 /static-temp/ URL。"""
    rel = os.path.relpath(png_path, str(TEMP_DIR)).replace(os.sep, "/")
    return "/static-temp/" + rel


# ---------------------------------------------------------------------------
# 路由
# ---------------------------------------------------------------------------

@router.get("/uploads/", summary="列出该用户上传过的文件（最近的排第一，前端默认选第一个）")
async def list_uploaded(
    request: Request,
    scope: str = Query("me", description="'me'=当前IP, 'all'=全部"),
):
    if scope.lower() == "me":
        entries = list_manifest_for_ip(get_client_ip(request), sort_desc_by_time=True)
    else:
        entries = list_all_manifests(sort_desc_by_time=True)
    out = []
    for e in entries:
        ec = dict(e)
        fp = resolve_file_path(e)
        if fp:
            ec["file_path"] = os.path.normpath(fp)
        out.append(ec)
    return {
        "code": 0,
        "message": "ok",
        "scope": scope,
        "client_ip": get_client_ip(request),
        "client_ip_sanitized": sanitize_ip(get_client_ip(request)),
        "count": len(out),
        "data": out,
    }


@router.get("/analyze/", summary="分析 mzML：返回峰列表（用于液相保留时间下拉 select），不画图")
# 注意：必须用同步 def。analyze_mzml 是阻塞式 CPU/IO 重活（单次约 6s），
# 若写成 async def 会占死 uvicorn 唯一的事件循环，导致同期页面跳转/静态资源请求被拖延数秒。
def analyze_upload(
    request: Request,
    uuid: str = Query(..., description="上传后返回的 entry.uuid"),
    scope: str = Query("me"),
    peak_window_size: int = Query(57, ge=3),
    max_peaks: Optional[int] = Query(None, ge=1, le=500),
):
    entry, fp = _entry_uuid_to_file(uuid, _scope_to_client_ip(scope, request))
    ext = (entry.get("ext") or "").lower()
    # 纯 MS：analyze 没意义（没有 LC 峰），返回一个"无峰"的纯 MS 结构，方便前端按 entry.type_category 分支渲染
    if ext in PURE_MS_EXTS or entry.get("type_category") == "MS":
        info: Dict[str, Any] = {
            "uuid": entry.get("uuid"),
            "mzml_path": fp,
            "n_ms1": 0,
            "rt_range_min": None,
            "rt_range_max": None,
            "tic_max_relative": 0.0,
            "peaks": [],
            "n_peaks": 0,
            "type_category": "MS",
            "out_root_infer": None,
        }
        info["original_name"] = entry.get("original_name")
        info["entry"] = entry
        return {"code": 0, "message": "ok", "data": info}
    if ext not in LCMS_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"仅 .mzML / .raw 支持 analyze；此文件扩展名={ext!r}（纯 MS 可直接调 /plot/ms 画图）")
    d = _get_or_load_dfoo(entry, fp, peak_window_size=peak_window_size, max_peaks=max_peaks)
    info = _build_analyze_info(d, entry)
    return {"code": 0, "message": "ok", "data": info}


@router.get("/plot/lc", summary="画 LC 图（TIC 原始），返回可直接 <img src='...'> 的文件")
# 同步 def：plot_lc_by_uuid 为阻塞式画图（单次约 6s），交由线程池执行，避免阻塞事件循环。
def plot_lc(
    request: Request,
    uuid: str = Query(...),
    scope: str = Query("me"),
    peak_window_size: int = Query(57, ge=3),
    max_peaks: Optional[int] = Query(None, ge=1, le=500),
    overwrite: bool = Query(False),
):
    entry, fp = _entry_uuid_to_file(uuid, _scope_to_client_ip(scope, request))
    ext = (entry.get("ext") or "").lower()
    if ext in PURE_MS_EXTS or entry.get("type_category") == "MS":
        raise HTTPException(status_code=400, detail="纯 MS 文件没有液相色谱图；请调用 /plot/ms")
    if ext not in LCMS_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"仅 .mzML / .raw 支持 LC plot；此文件扩展名={ext!r}")
    d = _get_or_load_dfoo(entry, fp, peak_window_size=peak_window_size, max_peaks=max_peaks)
    png = _plot_lc_from_dfoo(d, uuid=uuid, overwrite=overwrite)
    if not Path(png).is_file():
        raise HTTPException(status_code=500, detail="画图失败：未生成 png")
    return FileResponse(png, media_type="image/png",
                        filename=Path(png).name)


@router.get("/plot/ms", summary="画 MS 图（LC-MS: 传 peak_ms1_index/peak_n；纯 MS: 不传直接画单张）")
# 同步 def：内部 analyze_mzml / plot_ms_by_uuid_and_peak_index 均为阻塞重活，交由线程池执行。
def plot_ms(
    request: Request,
    uuid: str = Query(...),
    scope: str = Query("me"),
    peak_ms1_index: Optional[int] = Query(None, ge=0),
    peak_n: Optional[int] = Query(None, ge=1),
    peak_window_size: int = Query(57, ge=3),
    threshold_ratio: float = Query(0.02, ge=0.0, le=1.0),
    overwrite: bool = Query(False),
):
    entry, fp = _entry_uuid_to_file(uuid, _scope_to_client_ip(scope, request))
    ext = (entry.get("ext") or "").lower()

    # --- 分支 A：纯 MS（csv/parquet 或 type_category=MS）→ 不需要 peak_n/index，直接画整图 ---
    if ext in PURE_MS_EXTS or entry.get("type_category") == "MS":
        if peak_ms1_index is not None or peak_n is not None:
            # 传了参数但实际是纯 MS：忽略 peak 相关参数直接画（前端老代码可能会带）
            pass
        try:
            df = _read_uploaded_ms_df(fp, entry)
            png = _plot_pure_ms_png(df, entry, overwrite=overwrite)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=f"纯 MS 文件读取失败: {e}")
        if not Path(png).is_file():
            raise HTTPException(status_code=500, detail="画图失败：未生成 png")
        return FileResponse(png, media_type="image/png", filename=Path(png).name)

    # --- 分支 B：LC-MS（mzml/raw）→ peak_n 或 peak_ms1_index 至少传一个 ---
    if peak_ms1_index is None and peak_n is None:
        raise HTTPException(
            status_code=400,
            detail="LC-MS 文件需要 peak_ms1_index / peak_n 至少一个（纯 MS 画整图则不用传）")

    d = _get_or_load_dfoo(entry, fp, peak_window_size=peak_window_size)

    if peak_ms1_index is None:
        info = _build_analyze_info(d, entry)
        peaks: List[Dict[str, Any]] = info.get("peaks") or []
        if not (1 <= int(peak_n) <= len(peaks)):
            raise HTTPException(
                status_code=400,
                detail=f"peak_n={peak_n} 超出范围 (1..{len(peaks)})",
            )
        target = peaks[int(peak_n) - 1]
        peak_ms1_index = int(target["peak_ms1_index"])

    png = _plot_ms_from_dfoo(
        d,
        spectrum_index=int(peak_ms1_index),
        uuid=uuid,
        peak_n=peak_n,
        threshold_ratio=float(threshold_ratio),
        overwrite=overwrite,
    )
    if not Path(png).is_file():
        raise HTTPException(status_code=500, detail="画图失败：未生成 png")
    return FileResponse(png, media_type="image/png", filename=Path(png).name)


class AskForTimeReq(BaseModel):
    """AskForTime 预留接口的请求体（见 HTML/template/interfaces.md §5.1）。"""
    uuid: str
    file: Optional[str] = None
    rt: float
    unit: str = "min"
    peak_ms1_index: Optional[int] = None
    peak_n: Optional[int] = None


@router.post("/ask-for-time", summary="手动输入的保留时间 → 自动对齐最近数据点并返回对应质谱图")
async def ask_for_time(request: Request, req: AskForTimeReq):
    unit = (req.unit or "min").strip().lower()
    if unit not in ("min", "minute", "minutes", "分", "分钟"):
        raise HTTPException(status_code=400, detail=f"目前仅支持 unit='min'，收到 unit={req.unit!r}")
    if req.rt < 0:
        raise HTTPException(status_code=400, detail="保留时间不能为负数")

    entry, fp = _entry_uuid_to_file(req.uuid, get_client_ip(request))
    ext = (entry.get("ext") or "").lower()
    if ext in PURE_MS_EXTS or entry.get("type_category") == "MS":
        raise HTTPException(status_code=400, detail="纯 MS 文件没有液相色谱保留时间")
    if ext not in LCMS_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"仅 .mzML / .raw 支持按保留时间取谱；此文件扩展名={ext!r}")

    d = _get_or_load_dfoo(entry, fp)
    # 自动对齐到最近的数据点（DFOO.get_ms1_spectra 内部即按最近点对齐）
    idx = d.get_ms1_index_by_rt(float(req.rt))
    if idx is None:
        raise HTTPException(status_code=404, detail="该文件没有可用的一级质谱数据")
    spec = d.get_spectrum_by_index(idx)
    if spec is None:
        raise HTTPException(status_code=404, detail="该文件没有可用的一级质谱数据")

    png = _plot_ms_from_dfoo(d, spectrum_index=int(idx), uuid=req.uuid,
                             peak_n=None, threshold_ratio=0.02, overwrite=False)
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "uuid": req.uuid,
            "file": entry.get("original_name"),
            "rt_input": round(float(req.rt), 6),
            "rt_min": round(float(spec["rt_min"]), 6),
            "unit": "min",
            "peak_ms1_index": int(idx),
            "ms_png_url": _temp_png_url(png),
        },
    }


@router.post("/cleanup-idle-images", summary="清理长时间未活动的图片缓存（只清 .png，保留目录/源文件/manifest）")
# 同步 def：清理需遍历/删除大量文件，交线程池执行。
def cleanup_images(
    request: Request,
    idle_minutes: float = Query(DEFAULT_IDLE_MINUTES, ge=0.0),
    dry_run: bool = Query(False),
):
    result = cleanup_idle_images(idle_minutes=float(idle_minutes), dry_run=bool(dry_run))
    result["idle_minutes"] = float(idle_minutes)
    result["client_ip"] = get_client_ip(request)
    return {"code": 0, "message": "ok", "data": result}
