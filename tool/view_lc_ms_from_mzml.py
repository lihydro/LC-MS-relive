"""
LC-MS 联用 mzML 可视化工具
- 读取 mzML（一级质谱 MS1）
- 画 **原始** RAT (TIC relative) 图：不做平滑 / 不做基线矫正
- 查找 RAT 峰（沿用 scan_mzML.get_peak_list 的逻辑，内部用 handle_RAT 基线矫正后找峰）
- 对每个找到的峰，取对应时间点的 MS1 数据，画单张质谱图
  （样式与 parse_msp_and_plot.plot_msp_spectrum 完全一致；复用其画图代码风格）

保存目录结构：
  temp/upload/LC_MS_spectrum/
    ├── LC/<uuid>.png                         # LC TIC 图（uuid = mzML 文件名 stem，若无 uuid 自动生成）
    └── MS/<uuid>/
        ├── <uuid>-1.png                      # 第 1 个峰的 MS 质谱图（n 从 1 开始，按峰 RT 升序）
        ├── <uuid>-2.png
        └── ...
"""

import os
import sys
from pathlib import Path
from typing import Optional, List, Tuple, Dict, Any

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

TOOL_DIR = os.path.abspath(os.path.dirname(__file__))
BASE_DIR = os.path.abspath(os.path.join(TOOL_DIR, ".."))
TEMP_DIR = os.path.normpath(os.path.join(BASE_DIR, "temp"))

DATASET_ROOT = os.path.normpath(os.path.join(BASE_DIR, "dataset"))
# 题目规定"小数据库"根目录名 = file/upload/
UPLOAD_ROOT_CANDIDATES = [
    os.path.normpath(os.path.join(BASE_DIR, "file", "upload")),          # <--- 主路径（题目描述的 file/upload/[IP]/mzml/<uuid>.mzml）
    os.path.normpath(os.path.join(BASE_DIR, "files", "upload")),
    os.path.normpath(os.path.join(BASE_DIR, "file", "uploaded")),        # 兼容旧目录 core/handle/file.py 里的 file/uploaded
    os.path.normpath(os.path.join(BASE_DIR, "files", "uploaded")),
    os.path.normpath(os.path.join(BASE_DIR, "uploaded")),
    os.path.normpath(os.path.join(BASE_DIR, "upload")),
]
DEFAULT_SUB = "LC_MS_spectrum"    # 两个根目录下都用同一级子目录名

os.chdir(BASE_DIR)
if TOOL_DIR not in sys.path:
    sys.path.insert(0, TOOL_DIR)
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from scan_mzML import get_RAT, get_peak_list
import pyopenms as oms


# ---------- 复用 parse_msp_and_plot 的标题拼接 / 长折行 ----------
def _join_title_parts(title_parts):
    if not title_parts:
        return ""
    lines_w_break = [p for p in title_parts if "\n" in str(p)]
    one_liners   = [str(p).strip() for p in title_parts if "\n" not in str(p) and str(p).strip()]
    tail = " \u2014 ".join(one_liners)
    head = "".join(lines_w_break)
    title = head + tail
    return title.rstrip("\n")


def _apply_title_wrap(title: str, width=95) -> str:
    """长标题折行，折行后行首不会出现破折号/空格"""
    lines = title.split("\n")
    folded = []
    for line in lines:
        while len(line) > width:
            cut = line.rfind(" ", 0, width)
            if cut <= 0:
                break
            folded.append(line[:cut])
            line = line[cut + 1:]
        folded.append(line)
    return "\n".join(folded)


def _resolve_upload_root():
    for cand in UPLOAD_ROOT_CANDIDATES:
        if os.path.isdir(cand):
            return cand
    # 候选都不存在：退化为题目描述的字面路径 file/uploaded（即使不存在也可以做 path 前缀匹配）
    return os.path.normpath(os.path.join(BASE_DIR, "file", "uploaded"))


def _is_under(child_path: str, parent_path: str) -> bool:
    """判断 child_path（绝对路径）是否在 parent_path 目录下（兼容符号链接 resolve 前的字符级判断，且严格等于父目录不算"在里面"）。"""
    try:
        Path(child_path).relative_to(Path(parent_path))
    except ValueError:
        return False
    # 避免 child_path 本身就是 parent_path（相对结果 Path('.')）也被认为 True
    rel = os.path.relpath(child_path, parent_path)
    if rel in ("", ".", os.curdir):
        return False
    return True


def _infer_out_root_from_mzml_path(mzml_path: str) -> str:
    '''
    根据输入 mzML 文件的来源推断默认输出根：
    - 来自 dataset/    -> temp/          LC_MS_spectrum/
    - 来自 file/uploaded(及其别名) -> temp/upload/   LC_MS_spectrum/
    - 其他位置（兜底）                -> temp/          LC_MS_spectrum/
    '''
    abs_mzml = os.path.abspath(mzml_path)
    upload_root = _resolve_upload_root()

    if _is_under(abs_mzml, DATASET_ROOT):
        return os.path.normpath(os.path.join(TEMP_DIR, DEFAULT_SUB))
    if _is_under(abs_mzml, upload_root):
        return os.path.normpath(os.path.join(TEMP_DIR, "upload", DEFAULT_SUB))
    # 兜底：dataset/
    return os.path.normpath(os.path.join(TEMP_DIR, DEFAULT_SUB))


def load_ms1_by_index(mzml_path) -> List[Dict[str, Any]]:
    """同 ml_peak_to_parquet.load_ms1_by_index：返回顺序与 get_RAT 相同的 MS1 谱列表"""
    exp = oms.MSExperiment()
    oms.MzMLFile().load(mzml_path, exp)
    ms1_spectra = []
    for spectrum in exp:
        if spectrum.getMSLevel() == 1:
            rt_min = spectrum.getRT() / 60.0
            mz, intensity = spectrum.get_peaks()   # 解码 binaryDataArray
            ms1_spectra.append({
                "rt_min": float(rt_min),
                "mz": np.asarray(mz, dtype=np.float32),
                "intensity": np.asarray(intensity, dtype=np.float32),
            })
    return ms1_spectra


def _extract_uuid_from_path(mzml_path) -> str:
    """从 mzML 文件名提取 uuid；如果文件名看起来不像 uuid，就用 stem 本身"""
    stem = Path(mzml_path).stem
    return stem


def plot_lc_tic_raw(
    rt_min: np.ndarray,
    tic_relative: np.ndarray,
    save_path: str,
    uuid: str,
    peak_rt_min: Optional[List[float]] = None,
    peak_idx: Optional[List[int]] = None,
    figsize=(18, 4.6),
):
    """
    画 **原始** RAT 图（不做平滑、不做基线矫正）
    如果传了 peak_rt_min/peak_idx 会在峰顶打小红圆点 + 标注 RT 时间
    """
    fig, ax = plt.subplots(figsize=figsize)
    ax.plot(rt_min, tic_relative, color="#1f4e79", linewidth=0.9, alpha=0.95)

    if peak_rt_min is not None and len(peak_rt_min) > 0:
        peak_rt_arr = np.asarray(peak_rt_min, dtype=np.float64)
        # 找这些 rt 对应最接近的 tic 值
        nearest_tic = np.array([
            float(tic_relative[int(np.argmin(np.abs(rt_min - r)))]) for r in peak_rt_arr
        ])
        ax.scatter(peak_rt_arr, nearest_tic, s=34, color="#c0392b", zorder=3,
                   label=f"Peaks ({len(peak_rt_arr)})", edgecolors="white", linewidths=0.5)
        # 标注前 N 个强峰的 RT（避免太密 → 只取 top-N 按强度排序）
        top_n = min(8, len(peak_rt_arr))
        order = np.argsort(nearest_tic)[::-1][:top_n]
        for j, idx in enumerate(order):
            r = float(peak_rt_arr[idx])
            t = float(nearest_tic[idx])
            ax.annotate(f"{r:.2f}min", xy=(r, t), xytext=(0, 6),
                        textcoords="offset points", fontsize=7.5,
                        ha="center", color="#2c3e50")

    ax.set_xlabel("Retention Time (min)", fontsize=11)
    ax.set_ylabel("Relative TIC Abundance", fontsize=11)

    title_parts = [f"File: {uuid}\n",
                   "LC-TIC (raw, no smoothing, no baseline correction)"]
    if peak_idx is not None:
        title_parts.append(f"peaks={len(peak_idx)}")
    title = _apply_title_wrap(_join_title_parts(title_parts))
    ax.set_title(title, fontsize=10)

    ax.set_ylim(bottom=0.0, top=max(1.05, float(np.max(tic_relative)) * 1.08
                                    if len(tic_relative) else 1.05))
    ax.margins(x=0.0)                 # 去掉默认的横向 5% 留白
    ax.set_xlim(left=0.0)             # 横坐标从 0 开始，曲线起点紧贴 y 轴
    ax.grid(alpha=0.22, linestyle="--")
    if peak_rt_min is not None and len(peak_rt_min) > 0:
        ax.legend(fontsize=9, loc="upper right")
    fig.tight_layout(pad=0.35)

    Path(save_path).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(save_path, dpi=110, bbox_inches="tight", pad_inches=0.03)
    plt.close(fig)
    print(f"[LC] saved => {save_path}")
    return save_path


def plot_ms_spectrum_like_msp(
    mz: np.ndarray,
    intensity_raw: np.ndarray,
    save_path: str,
    rt_min: Optional[float] = None,
    peak_ms1_index: Optional[int] = None,
    uuid: Optional[str] = None,
    peak_n: Optional[int] = None,
    precursor_mz: Optional[float] = None,
    threshold_ratio: float = 0.02,
    figsize=(18, 4.6),
):
    """
    样式与 parse_msp_and_plot.plot_msp_spectrum 完全一致：
    - 相对丰度归一化到 0~100%（保留 threshold_ratio*max 以上的峰，同 ml_peak_to_parquet 默认）
    - vlines(#1f4e79)、precursor 红色虚线 legend、top5 mz 标注、grid(alpha=.22--)
    - 标题: 文件名 / rt_min / 峰序号
    """
    mz = np.asarray(mz, dtype=np.float64).reshape(-1)
    intensity_raw = np.asarray(intensity_raw, dtype=np.float64).reshape(-1)
    if len(mz) == 0 or len(intensity_raw) == 0:
        raise ValueError("空 MS 谱，无法画图")

    # 阈值过滤 + 归一化到 0~100
    max_int = float(np.max(intensity_raw))
    if max_int <= 0:
        rel = np.zeros_like(intensity_raw)
    else:
        threshold = max_int * threshold_ratio
        mask = intensity_raw >= threshold
        mz = mz[mask]
        intensity_raw = intensity_raw[mask]
        rel = intensity_raw / max_int * 100.0

    fig, ax = plt.subplots(figsize=figsize)
    ax.vlines(mz, ymin=0, ymax=rel, colors="#1f4e79", linewidths=0.9, alpha=0.95)

    if precursor_mz is not None and not np.isnan(precursor_mz):
        ax.axvline(precursor_mz, color="#c0392b", linestyle=":", linewidth=1.1, alpha=0.8,
                   label=f"Precursor m/z = {precursor_mz:.6f}")

    ax.set_xlabel("m/z", fontsize=11)
    ax.set_ylabel("Relative Intensity (%)", fontsize=11)

    title_parts = []
    if uuid:
        title_parts.append(f"File: {uuid}\n")
    sub_parts = []
    if rt_min is not None:
        sub_parts.append(f"RT = {rt_min:.3f} min")
    if peak_ms1_index is not None:
        sub_parts.append(f"MS1 idx = {peak_ms1_index}")
    if peak_n is not None:
        sub_parts.append(f"peak #{peak_n}")
    sub_parts.append(f"peaks = {len(mz)}")
    if sub_parts:
        title_parts.append("  |  ".join(sub_parts))
    title = _apply_title_wrap(_join_title_parts(title_parts))
    ax.set_title(title, fontsize=10)

    if len(rel) >= 1:
        top_idx = np.argsort(rel)[-5:][::-1]
        already = set()
        for i in top_idx:
            m = float(mz[i])
            r = float(rel[i])
            if any(abs(m - a) < 1e-4 for a in already):
                continue
            already.add(m)
            ax.annotate(f"{m:.3f}", xy=(m, r), xytext=(0, 5), textcoords="offset points",
                        fontsize=8, ha="center", color="#2c3e50")

    ax.set_ylim(bottom=0, top=105)
    ax.margins(x=0.01)                # 收窄默认的横向 5% 留白
    ax.grid(alpha=0.22, linestyle="--")
    if precursor_mz is not None and not np.isnan(precursor_mz):
        ax.legend(fontsize=9, loc="upper right")
    fig.tight_layout(pad=0.35)

    Path(save_path).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(save_path, dpi=110, bbox_inches="tight", pad_inches=0.03)
    plt.close(fig)
    print(f"[MS#{peak_n}] saved => {save_path}")
    return save_path


def _load_mzml_for_lc_ms(
    mzml_path: str,
    peak_window_size: int = 57,
    max_peaks: Optional[int] = None,
) -> Dict[str, Any]:
    """
    （内部工具，供 analyze_mzml / plot_* 复用）
    读取 mzML，找到 LC 峰列表（用于前端 select 下拉），但不画图。
    返回的 dict 内有：rt_min_arr, tic_rel_arr, peak_idx_list, peak_rt_list,
                      ms1_spectra, uuid, mzml_path
    """
    mzml_path = os.path.abspath(mzml_path)
    if not os.path.isfile(mzml_path):
        raise FileNotFoundError(mzml_path)
    uuid = _extract_uuid_from_path(mzml_path)

    raw_rat = get_RAT(mzml_path, MS_level=1)
    rt_min_list, tic_rel_list = zip(*raw_rat)
    rt_min_arr = np.asarray(rt_min_list, dtype=np.float64)
    tic_rel_arr = np.asarray(tic_rel_list, dtype=np.float64)

    peak_idx_list_raw: List[int] = list(get_peak_list(raw_rat, intence=peak_window_size))
    peak_idx_list = [int(i) for i in peak_idx_list_raw if 0 <= i < len(rt_min_arr)]

    if max_peaks is not None and len(peak_idx_list) > max_peaks:
        intensities_at = np.array([float(tic_rel_arr[i]) for i in peak_idx_list])
        order = np.argsort(intensities_at)[::-1][:max_peaks]
        peak_idx_list = sorted([peak_idx_list[j] for j in order])

    peak_rt_list = [float(rt_min_arr[i]) for i in peak_idx_list]
    peak_rel_list = [float(tic_rel_arr[i]) for i in peak_idx_list]

    ms1_spectra = load_ms1_by_index(mzml_path)
    if len(ms1_spectra) != len(rt_min_arr):
        rt_of_ms1 = np.array([s["rt_min"] for s in ms1_spectra])

        def _closest_ms1_idx(rt_target: float) -> int:
            return int(np.argmin(np.abs(rt_of_ms1 - rt_target)))

        spec_getter = lambda pk_idx: ms1_spectra[_closest_ms1_idx(float(rt_min_arr[pk_idx]))]  # noqa: E731
    else:
        spec_getter = lambda pk_idx: ms1_spectra[pk_idx]  # noqa: E731

    return {
        "mzml_path": mzml_path,
        "uuid": uuid,
        "rt_min_arr": rt_min_arr,
        "tic_rel_arr": tic_rel_arr,
        "peak_idx_list": peak_idx_list,
        "peak_rt_list": peak_rt_list,
        "peak_rel_list": peak_rel_list,
        "ms1_spectra": ms1_spectra,
        "spec_getter": spec_getter,
    }


def build_lc_out_dirs(mzml_path: str, out_root: Optional[str] = None,
                      uuid: Optional[str] = None):
    """返回 (out_root, lc_dir, ms_dir) 并 mkdir。uuid 缺省时用文件名 stem。"""
    mzml_path = os.path.abspath(mzml_path)
    if uuid is None:
        uuid = _extract_uuid_from_path(mzml_path)
    if out_root is None:
        out_root = _infer_out_root_from_mzml_path(mzml_path)
    out_root = os.path.normpath(out_root)
    lc_dir = os.path.normpath(os.path.join(out_root, "LC"))
    ms_dir = os.path.normpath(os.path.join(out_root, "MS", uuid))
    Path(lc_dir).mkdir(parents=True, exist_ok=True)
    Path(ms_dir).mkdir(parents=True, exist_ok=True)
    return out_root, lc_dir, ms_dir


def analyze_mzml(
    mzml_path: str,
    peak_window_size: int = 57,
    max_peaks: Optional[int] = None,
) -> Dict[str, Any]:
    """
    前端友好的"分析"接口：**只分析 + 给前端下拉 select 用的峰列表，不画图**。

    Returns
    -------
    dict  （纯 JSON 可序列化，无 numpy 对象）
        {
          "mzml_path", "uuid",
          "n_ms1": 扫描数, "rt_range_min", "rt_range_max", "tic_max_relative": 1.0,
          "peaks": [
            {"n": 1, "peak_ms1_index": 42, "rt_min": 1.234, "tic_relative": 0.912,
             "label": "1.23 min  (idx 42)  TIC 91.2%"},
            ...  按 RT 升序
          ],
          "n_peaks": len(peaks),
          "out_root_infer": 推断的默认画图输出根 (供后端 plot_lc/plot_ms 参考)
        }
    """
    ctx = _load_mzml_for_lc_ms(mzml_path, peak_window_size=peak_window_size, max_peaks=max_peaks)
    out_root_infer = _infer_out_root_from_mzml_path(mzml_path)
    peaks = []
    for n_1based, (pk_idx, rt, rel) in enumerate(
            zip(ctx["peak_idx_list"], ctx["peak_rt_list"], ctx["peak_rel_list"]), start=1):
        peaks.append({
            "n": n_1based,
            "peak_ms1_index": int(pk_idx),
            "rt_min": round(float(rt), 6),
            "tic_relative": round(float(rel), 6),
            "label": (f"{rt:.2f} min  (idx {int(pk_idx)})  "
                      f"TIC {float(rel) * 100:.1f}%"),
        })
    rt_arr = ctx["rt_min_arr"]
    return {
        "mzml_path": ctx["mzml_path"],
        "uuid": ctx["uuid"],
        "n_ms1": int(len(rt_arr)),
        "rt_range_min": round(float(rt_arr[0]), 6) if len(rt_arr) else None,
        "rt_range_max": round(float(rt_arr[-1]), 6) if len(rt_arr) else None,
        "tic_max_relative": 1.0,
        "peaks": peaks,
        "n_peaks": int(len(peaks)),
        "out_root_infer": out_root_infer,
    }


def plot_lc_by_uuid(
    mzml_path: str,
    out_root: Optional[str] = None,
    uuid: Optional[str] = None,
    peak_window_size: int = 57,
    max_peaks: Optional[int] = None,
    overwrite: bool = True,
) -> str:
    """只画 LC TIC 图并返回 png 路径。overwrite=False 且已存在时直接跳过重画。"""
    ctx = _load_mzml_for_lc_ms(mzml_path, peak_window_size=peak_window_size, max_peaks=max_peaks)
    if uuid is None:
        uuid = ctx["uuid"]
    _, lc_dir, _ = build_lc_out_dirs(mzml_path, out_root=out_root, uuid=uuid)
    lc_png = os.path.normpath(os.path.join(lc_dir, f"{uuid}.png"))
    if (not overwrite) and os.path.isfile(lc_png) and os.path.getsize(lc_png) > 0:
        return lc_png
    plot_lc_tic_raw(ctx["rt_min_arr"], ctx["tic_rel_arr"], save_path=lc_png,
                    uuid=uuid,
                    peak_rt_min=ctx["peak_rt_list"],
                    peak_idx=ctx["peak_idx_list"])
    return lc_png


def plot_ms_by_uuid_and_peak_index(
    mzml_path: str,
    peak_ms1_index: int,
    peak_n: Optional[int] = None,
    out_root: Optional[str] = None,
    uuid: Optional[str] = None,
    peak_window_size: int = 57,
    threshold_ratio: float = 0.02,
    overwrite: bool = True,
) -> str:
    """
    画指定 peak_ms1_index (RT 下拉 select 选中的那个峰) 的质谱图。
    - 文件名：如果 peak_n 给了，用 <uuid>-<peak_n>.png（和原来批量一致，前端好匹配）
              否则用 <uuid>-ms1idx-<peak_ms1_index>.png（兜底唯一性）
    """
    ctx = _load_mzml_for_lc_ms(mzml_path, peak_window_size=peak_window_size)
    if uuid is None:
        uuid = ctx["uuid"]
    _, _, ms_dir = build_lc_out_dirs(mzml_path, out_root=out_root, uuid=uuid)

    if peak_ms1_index < 0:
        raise ValueError(f"peak_ms1_index={peak_ms1_index} 非法")

    # peak_n 是前端传的（来自 analyze_mzml 返回的 peaks[].n），用来写和批量一致的文件名。
    if peak_n is not None and int(peak_n) >= 1:
        fname = f"{uuid}-{int(peak_n)}.png"
    else:
        fname = f"{uuid}-ms1idx-{int(peak_ms1_index)}.png"
    ms_png = os.path.normpath(os.path.join(ms_dir, fname))

    if (not overwrite) and os.path.isfile(ms_png) and os.path.getsize(ms_png) > 0:
        return ms_png

    spec = ctx["spec_getter"](int(peak_ms1_index))
    rt_at = float(spec["rt_min"])
    return plot_ms_spectrum_like_msp(
        mz=spec["mz"], intensity_raw=spec["intensity"],
        save_path=ms_png,
        rt_min=rt_at, peak_ms1_index=int(peak_ms1_index),
        uuid=uuid, peak_n=peak_n,
        precursor_mz=None,
        threshold_ratio=threshold_ratio,
    )


def cleanup_idle_images(
    root_dirs: Optional[List[str]] = None,
    idle_minutes: float = 30.0,
    dry_run: bool = False,
) -> Dict[str, int]:
    """
    清除图片缓存（只清图片文件，不动目录结构）：
      - 仅删除 `.png` 后缀
      - 条件：文件最后修改时间距今 > idle_minutes
      - 绝不删 .mzML / .json / 任何 manifest 类文件
      - 目录永远保留（mkdirs 下次还会用）

    Parameters
    ----------
    root_dirs : None 或 list of str
      None 时默认清理：temp/LC_MS_spectrum、temp/upload/LC_MS_spectrum、
                         以及 UPLOAD_ROOT_CANDIDATES 下的图。
    idle_minutes : float
      长时间不活动阈值，默认 30 分钟。
    dry_run : bool
      True 时只返回统计数，不真删。

    Returns
    -------
    {"checked": int, "deleted": int, "skipped": int, "errors": int}
    """
    import time
    now = time.time()
    idle_s = float(idle_minutes) * 60.0

    if root_dirs is None:
        root_dirs = [
            os.path.normpath(os.path.join(TEMP_DIR, DEFAULT_SUB)),
            os.path.normpath(os.path.join(TEMP_DIR, "upload", DEFAULT_SUB)),
            os.path.normpath(os.path.join(TEMP_DIR, "upload", "MS_spectrum")),   # 纯 MS 上传缓存
        ]

    checked = deleted = skipped = errors = 0
    for root in root_dirs:
        if not os.path.isdir(root):
            continue
        for dirpath, _dirnames, filenames in os.walk(root):
            for fn in filenames:
                fp = os.path.join(dirpath, fn)
                checked += 1
                try:
                    if not fn.lower().endswith(".png"):
                        skipped += 1
                        continue
                    mtime = os.path.getmtime(fp)
                    if (now - mtime) <= idle_s:
                        skipped += 1
                        continue
                    if dry_run:
                        deleted += 1
                        continue
                    os.remove(fp)
                    deleted += 1
                except OSError as e:
                    errors += 1
                    print(f"[cleanup_idle_images] skip err {type(e).__name__}: {fp}")
    return {"checked": checked, "deleted": deleted, "skipped": skipped, "errors": errors}


def process_mzml(
    mzml_path: str,
    peak_window_size: int = 57,
    threshold_ratio: float = 0.02,
    out_root: Optional[str] = None,
    max_peaks: Optional[int] = None,
    show: bool = False,
) -> Dict[str, Any]:
    """
    主入口：读取 mzML，画 LC 图 + 每个峰一张 MS 图。

    Parameters
    ----------
    mzml_path : str
    peak_window_size : int
        传给 get_peak_list 的 local_extremum 窗口大小（沿用 scan_mzML 默认 57）
    threshold_ratio : float
        MS 峰过滤阈值（相对最大强度 >= threshold_ratio 才保留 + 归一化画图），
        默认 0.02，与 ml_peak_to_parquet 一致
    out_root : str or None
        **不写死，按输入文件来源自动推断**（默认 None 时生效）：
        - 输入路径位于 <项目>/dataset/...          -> temp/LC_MS_spectrum
        - 输入路径位于 <项目>/file/uploaded/...    -> temp/upload/LC_MS_spectrum
          （兼容别名：files/uploaded、file/upload、files/upload、uploaded、upload 目录存在的也当 uploaded）
        - 其他路径 / 都不命中                    -> temp/LC_MS_spectrum（兜底）
        显式传入 out_root=str 时，直接用传入的路径，不做推断。
    max_peaks : int or None
        最多画前 N 个峰（按 RAT 峰顶从高到低排序后截前 N）；None 画全部
    show : bool
        画图后是否 plt.show()（题目说"不用显示"，默认 False）

    Returns
    -------
    dict
        {"uuid", "lc_png", "ms_pngs": [{"n","rt_min","ms1_idx","png"}], "n_peaks_total"}
    """
    mzml_path = os.path.abspath(mzml_path)
    if not os.path.isfile(mzml_path):
        raise FileNotFoundError(mzml_path)

    ctx = _load_mzml_for_lc_ms(mzml_path, peak_window_size=peak_window_size, max_peaks=max_peaks)
    uuid = ctx["uuid"]
    out_root_used, _lc_dir, _ms_dir = build_lc_out_dirs(mzml_path, out_root=out_root, uuid=uuid)

    # 1) 画 LC 原始 TIC 图
    lc_png = plot_lc_by_uuid(mzml_path, out_root=out_root_used, uuid=uuid,
                             peak_window_size=peak_window_size, max_peaks=max_peaks)

    # 2) 逐个峰画 MS 图
    ms_entries = []
    for n_1based, pk_idx in enumerate(ctx["peak_idx_list"], start=1):
        spec = ctx["spec_getter"](pk_idx)
        rt_at = float(spec["rt_min"])
        ms_png = plot_ms_by_uuid_and_peak_index(
            mzml_path, peak_ms1_index=int(pk_idx), peak_n=n_1based,
            out_root=out_root_used, uuid=uuid,
            peak_window_size=peak_window_size,
            threshold_ratio=threshold_ratio,
        )
        ms_entries.append({
            "n": n_1based,
            "peak_ms1_index": int(pk_idx),
            "rt_min": round(rt_at, 6),
            "png": ms_png,
        })

    # show=False（默认）才关所有图；show=True 交给用户自己控制
    if not show:
        plt.close("all")

    return {
        "uuid": uuid,
        "mzml_path": mzml_path,
        "out_root": out_root_used,
        "lc_png": lc_png,
        "ms_pngs": ms_entries,
        "n_peaks_total": len(ctx["peak_idx_list"]),
    }


if __name__ == "__main__":
    example = r"e:\software\Project\LC-MS-relive\dataset\fromLab\mzML\00ae7646-d9c4-4f04-8712-3592e5fb2b0c.mzML"
    res = process_mzml(example, max_peaks=10)
    print()
    print(f"uuid          = {res['uuid']}")
    print(f"LC png        = {res['lc_png']}")
    print(f"MS peaks found = {res['n_peaks_total']}")
    for e in res["ms_pngs"][:6]:
        print(f"  MS #{e['n']:>2}  rt={e['rt_min']:.3f} min  ms1_idx={e['peak_ms1_index']:<5}  -> {e['png']}")
    if len(res["ms_pngs"]) > 6:
        print(f"  ... 以及剩余 {len(res['ms_pngs']) - 6} 张 MS 图")
