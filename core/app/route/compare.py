'''
质谱分析比对（用户质谱 vs 谱库质谱）。

流程：
  1) 取用户质谱：LC-MS 上传文件按峰下标 / 保留时间对齐到的 MS1，或上传的纯质谱（.csv / .parquet）；
  2) 用 vectorize_user 把用户质谱转成 n 维向量（整数化 m/z 作下标）；
  3) 由 DatasetBuilder 把谱库全量装载进 DFML，一次性转成 LibraryIndex（常驻内存的稀疏向量矩阵）；
  4) 用户向量补齐到相同长度（补 0，不同谱覆盖的 m/z 范围不同）后与全库做余弦相似度；
  5) 取相似度前 top_n（默认 10），从谱库中读回谱名与峰数据，
     组装成前端 window.LCMS 可用载荷（ms / similar_spectra / library_ms，见 HTML/template/interfaces.md）；
  6) 前端选中某条候选谱时，再按 uuid 请求 /compare/ms 取该谱的 PNG——
     与原始质谱图共用同一套绘图样式（tool/view_ms_from_pqt.plot），便于并排观察。
'''
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from core.compare.datasetbuilder import DEFAULT_DATASET_NAME, get_library_index
from core.compare.datascan import vectorize_user
from core.compare.analize_esi import MSdataESI
from core.app.route.viewer_lcms import (
    LCMS_EXTS,
    PURE_MS_EXTS,
    TEMP_DIR,
    _entry_uuid_to_file,
    _get_or_load_dfoo,
    _read_uploaded_ms_df,
    _scope_to_client_ip,
)
from tool.dataset_info import list_datasets
from tool.view_ms_from_pqt import plot as plot_pqt_ms

router = APIRouter(tags=["compare"])

DEFAULT_TOP_N = 10

# 谱库质谱图 PNG 缓存目录（在 temp/upload/MS_spectrum 下，可被 cleanup-idle-images 一并清理）
LIB_MS_PNG_DIR = os.path.normpath(os.path.join(TEMP_DIR, "upload", "MS_spectrum", "library"))


# ---------------------------------------------------------------------------
# 向量比对
# ---------------------------------------------------------------------------

def scan_dataset(user_vec,
                 dataset_name: str = DEFAULT_DATASET_NAME,
                 top_n: int = DEFAULT_TOP_N,
                 limit: int = 0) -> Tuple[List[Tuple[int, float]], int]:
    '''
    在谱库中扫描：用常驻的 LibraryIndex（整库稀疏向量矩阵）一次性算出全库余弦相似度
    :param user_vec: 用户质谱向量（core.math.Vector.Vector）
    :param dataset_name: 谱库数据集名（dataset/dataset_info.json 中注册）
    :param top_n: 保留的相似谱条数
    :param limit: 只在前 limit 条谱中比较，0 = 全部
    :return: (相似度前 top_n 的 [(谱行下标, similarity)]（降序）, 实际参与比对的谱条数)
    '''
    index = get_library_index(dataset_name)
    return index.query(user_vec, top_n=max(1, int(top_n)), limit=limit)


def _spectrum_out(mz, intensity) -> Dict[str, list]:
    '''质谱峰数组 → 前端 JSON 数组'''
    return {
        "mz": np.asarray(mz, dtype=np.float64).round(6).tolist(),
        "intensity": np.asarray(intensity, dtype=np.float64).round(6).tolist(),
    }


def compare_spectrum(user_spectrum: Dict[str, Any],
                     dataset_name: str = DEFAULT_DATASET_NAME,
                     top_n: int = DEFAULT_TOP_N,
                     limit: int = 0) -> Dict[str, Any]:
    '''
    核心比对：用户质谱 vs 谱库 → 前端载荷
    :param user_spectrum: 用户质谱 {"mz": [...], "intensity": [...]}
    :return: {"ms", "similar_spectra", "library_ms", "n_scanned", "dataset", "top_n"}
    '''
    user_vec = vectorize_user(user_spectrum)
    index = get_library_index(dataset_name)
    hits, scanned = index.query(user_vec, top_n=top_n, limit=limit)

    similar_spectra: List[Dict[str, Any]] = []
    library_ms: Dict[str, Dict[str, list]] = {}     # 谱名 → 谱图，供前端联动切换
    for rank, (row, similarity) in enumerate(hits, start=1):
        name = index.names[row] or index.uuids[row] or f"hit-{rank}"
        similar_spectra.append({
            "id": index.uuids[row] or name,
            "name": name,
            "similarity": round(float(similarity), 6),
        })
        mz, intensity = index.spectrum(row)
        library_ms[name] = _spectrum_out(mz, intensity)

    return {
        "ms": _spectrum_out(user_spectrum["mz"], user_spectrum["intensity"]),
        "n_scanned": scanned,
        "dataset": dataset_name,
        "top_n": len(similar_spectra),
        "similar_spectra": similar_spectra,
        "library_ms": library_ms,
    }


def plot_library_ms_png(dataset_name: str,
                        lib_uuid: str = "",
                        lib_name: str = "",
                        overwrite: bool = False) -> str:
    '''
    把谱库中的一条谱渲染成 PNG（复用原始质谱图的绘图样式：丰度归一化 0-100%、#1f4e79 棒线、
    网格线、峰位标注、折行标题），供前端与原始质谱图并排观察。
    :param lib_uuid: 谱库 uuid（similar_spectra[].id）
    :param lib_name: 谱名，uuid 缺失时的兜底定位方式
    :return: png 绝对路径（同名文件已存在时直接复用，不重画）
    '''
    index = get_library_index(dataset_name)
    row = index.row_of_uuid(lib_uuid)
    if row < 0:
        row = index.row_of_name(lib_name)
    if row < 0:
        raise HTTPException(status_code=404,
                            detail=f"谱库 {dataset_name} 中未找到该谱：uuid={lib_uuid!r} name={lib_name!r}")

    png_dir = os.path.normpath(os.path.join(LIB_MS_PNG_DIR, dataset_name))
    Path(png_dir).mkdir(parents=True, exist_ok=True)
    key = os.path.basename(index.uuids[row]) or f"row{row}"   # basename 兜底，避免文件名穿越
    save_path = os.path.normpath(os.path.join(png_dir, f"{key}.png"))
    if (not overwrite) and os.path.isfile(save_path) and os.path.getsize(save_path) > 0:
        return save_path

    mz, intensity = index.spectrum(row)
    df = pd.DataFrame([{
        "mz_list": np.asarray(mz, dtype=np.float64),
        "ms_relative_intensity_list": np.asarray(intensity, dtype=np.float64),
    }])
    return plot_pqt_ms(
        df=df, save_path=save_path, show=False,
        manifest_row=None, dataset_name=dataset_name, uuid=index.uuids[row] or None,
        title_extra=f"Library · {dataset_name}",
    )


# ---------------------------------------------------------------------------
# 用户质谱来源
# ---------------------------------------------------------------------------

def _get_user_spectrum(uuid: str,
                       scope_client_ip: Optional[str],
                       peak_ms1_index: Optional[int] = None,
                       rt_min: Optional[float] = None) -> Tuple[Dict[str, Any], Dict[str, Any], Optional[int], Optional[float]]:
    '''
    取用户质谱：LC-MS 上传文件（按峰下标 / 保留时间对齐到最近的 MS1）或上传的纯质谱
    :return: (manifest 条目, {"mz", "intensity"}, peak_ms1_index, rt_min)
    '''
    entry, file_path = _entry_uuid_to_file(uuid, scope_client_ip)
    ext = (entry.get("ext") or "").lower()

    # 纯质谱：整张谱就是用户质谱
    if ext in PURE_MS_EXTS or entry.get("type_category") == "MS":
        df = _read_uploaded_ms_df(file_path, entry)
        row0 = df.iloc[0]
        return entry, {"mz": row0["mz_list"], "intensity": row0["ms_relative_intensity_list"]}, None, None

    if ext not in LCMS_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"不支持比对的扩展名={ext!r}（仅 .mzML / .raw / .csv / .parquet）")

    # LC-MS：按峰下标 > 保留时间 > 首个液相色谱峰 的顺序定位质谱
    d = _get_or_load_dfoo(entry, file_path)
    if peak_ms1_index is not None:
        idx = int(peak_ms1_index)
    elif rt_min is not None:
        idx = d.get_ms1_index_by_rt(float(rt_min))
    else:
        peak_idx_list = list(d.data["LC"]["peak_idx_list"] or [])
        if not peak_idx_list:
            raise HTTPException(status_code=400, detail="该文件未检测到液相色谱峰，请指定 peak_ms1_index 或 rt_min")
        idx = int(peak_idx_list[0])
    if idx is None:
        raise HTTPException(status_code=404, detail="该文件没有可用的一级质谱数据")

    spec = d.get_spectrum_by_index(idx)
    if spec is None:
        raise HTTPException(status_code=404, detail=f"该文件没有下标为 {idx} 的一级质谱")
    return entry, {"mz": spec["mz"], "intensity": spec["intensity"]}, int(idx), round(float(spec["rt_min"]), 6)


# 同步 def：全库比对是 CPU/IO 密集操作，交给 FastAPI 线程池执行，避免阻塞事件循环（首次建索引稍慢）
@router.get("/compare/", summary="质谱分析比对：用户质谱 vs 谱库，返回相似度前 N 的谱图")
def compare_uploaded(
    request: Request,
    uuid: str = Query(..., description="上传后返回的 entry.uuid"),
    scope: str = Query("me", description="'me'=当前IP, 'all'=全部"),
    peak_ms1_index: Optional[int] = Query(None, ge=0, description="LC-MS：选中的 MS1 下标"),
    rt_min: Optional[float] = Query(None, ge=0.0, description="LC-MS：选中的保留时间 /min"),
    dataset: str = Query(DEFAULT_DATASET_NAME, description="谱库数据集名（见 dataset/dataset_info.json）"),
    top_n: int = Query(DEFAULT_TOP_N, ge=1, le=100, description="返回的相似谱条数"),
    limit: int = Query(0, ge=0, description="只扫描谱库前 limit 个文件，0 = 全部"),
):
    if dataset not in list_datasets():
        raise HTTPException(status_code=400, detail=f"未知谱库 dataset={dataset!r}，可用: {list_datasets()}")

    entry, user_spectrum, idx, rt = _get_user_spectrum(
        uuid, _scope_to_client_ip(scope, request),
        peak_ms1_index=peak_ms1_index, rt_min=rt_min,
    )
    data = compare_spectrum(user_spectrum, dataset_name=dataset, top_n=top_n, limit=limit)
    data.update({
        "uuid": entry.get("uuid"),
        "file": entry.get("original_name"),
        "type_category": entry.get("type_category"),
        "peak_ms1_index": idx,
        "rt_min": rt,
    })
    return {"code": 0, "message": "ok", "data": data}


@router.get("/compare/ms", summary="谱库单条谱的质谱图 PNG（样式与原始质谱图一致，可直接 <img src>）")
def compare_library_ms(
    dataset: str = Query(DEFAULT_DATASET_NAME, description="谱库数据集名（见 dataset/dataset_info.json）"),
    uuid: str = Query("", description="谱库中该条谱的 uuid，即 similar_spectra[].id"),
    name: str = Query("", description="谱名，uuid 缺失时的兜底定位方式"),
    overwrite: bool = Query(False, description="true = 强制重画（忽略已有缓存）"),
):
    if dataset not in list_datasets():
        raise HTTPException(status_code=400, detail=f"未知谱库 dataset={dataset!r}，可用: {list_datasets()}")
    png = plot_library_ms_png(dataset, lib_uuid=uuid, lib_name=name, overwrite=overwrite)
    return FileResponse(png, media_type="image/png")

@router.get("/compare/molecule", summary="质谱分析比对：根据质谱返回分子式")
def get_molecule(
    user_spectrum: dict = Query(..., description="用户质谱，格式：{'mz': [...], 'intensity': [...]}"),
    mode: str = Query("negative", description="ion mode, 'negative' or 'positive'"),
):
    d = MSdataESI(user_spectrum["mz"], user_spectrum["intensity"], mode=mode)
    return {"code": 0, "message": "ok", "data": d.analyze()[:DEFAULT_TOP_N]}

if __name__ == "__main__":
    # 自测：拿谱库里的第 1 条谱冒充用户质谱，应与它自己最相似（相似度 ≈ 1）
    demo_index = get_library_index()
    demo_mz, demo_intensity = demo_index.spectrum(0)
    result = compare_spectrum({"mz": demo_mz, "intensity": demo_intensity}, top_n=5)
    print(f"[compare] scanned={result['n_scanned']} top_n={result['top_n']}")
    for item in result["similar_spectra"]:
        print(f"  {item['similarity']:.4f}  {item['name']}")
