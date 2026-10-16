'''
非LC-MS数据查看
纯MS数据parquet文件查看、作图
'''

import numpy as np
import pandas as pd
import os
import sys
from pathlib import Path
from typing import Optional, Dict, Any

import matplotlib.pyplot as plt

base_dir = os.path.abspath(os.path.dirname(__file__))
os.chdir(os.path.join(base_dir, ".."))

PROJECT_ROOT = os.path.abspath(os.path.join(base_dir, ".."))
TEMP_DIR = os.path.normpath(os.path.join(PROJECT_ROOT, "temp"))

if base_dir not in sys.path:
    sys.path.insert(0, base_dir)
from dataset_info import get_dataset_info, get_dataset_dic




def read_parquet_back(parquet_path):
    df = pd.read_parquet(parquet_path)
    
    def _decode(col):
        if isinstance(col, (bytes, bytearray)):
            return np.frombuffer(col, dtype=np.float32)
        return col
    
    df['mz_list'] = df['mz_list'].apply(_decode)
    df['ms_relative_intensity_list'] = df['ms_relative_intensity_list'].apply(_decode)
    return df

def read_csv_to_get_file_uuid(dataset_name, name):
    '''
    只有纯MS数据库才有物质名与文件uuid的对应关系
    '''
    dataset_dic = get_dataset_dic()
    if dataset_name in dataset_dic:
        manifest_path = dataset_dic[dataset_name]["manifest_path"]
        manifest = pd.read_csv(manifest_path)
        ls_name = manifest["name"].tolist()
        if name not in ls_name:
            return None
        ls_uuid = manifest["uuid"].tolist()
        uuid = ls_uuid[ls_name.index(name)]
        print(f"[tool] get file:{dataset_name}-{name} uuid:{uuid}")
        return uuid
    else:
        return None
def get_file_path(dataset_name, name):
    uuid = read_csv_to_get_file_uuid(dataset_name, name)
    if uuid is None:
        return None
    dataset_dic = get_dataset_dic()
    return os.path.normpath(os.path.join(
        dataset_dic[dataset_name]["parquet_dir"], f"{uuid}.parquet"
    ))
def get_df(dataset_name, name):
    file_path = get_file_path(
        dataset_name,
        name
    )
    if file_path is None:
        return None
    return read_parquet_back(file_path)
def _join_title_parts(title_parts):
    '''
    解析标题 parts：
    - 若某字符串本身含换行 '\n'（例如 "Name: xxx\n" / "SMILES: xxx\n"），保持独立一行
    - 其余普通短标签，用 " — " 连接成最后一行
    - 不会在任何换行后的行首插入 " - " / " — "
    '''
    if not title_parts:
        return ""
    lines_w_break = [p for p in title_parts if "\n" in str(p)]
    one_liners   = [str(p).strip() for p in title_parts if "\n" not in str(p) and str(p).strip()]
    tail = " — ".join(one_liners)
    head = "".join(lines_w_break)
    title = head + tail
    return title.rstrip("\n")


def _build_manifest_lookup(dataset_name):
    dataset_dic = get_dataset_dic()
    if dataset_name not in dataset_dic:
        return None, None
    manifest_path = dataset_dic[dataset_name]["manifest_path"]
    manifest = pd.read_csv(manifest_path)
    return manifest, manifest.set_index("uuid")


def _lookup_manifest_row(dataset_name, uuid):
    dataset_dic = get_dataset_dic()
    if dataset_name not in dataset_dic:
        return None
    manifest_path = dataset_dic[dataset_name]["manifest_path"]
    manifest = pd.read_csv(manifest_path)
    matches = manifest[manifest["uuid"] == uuid]
    if len(matches) == 0:
        return None
    return matches.iloc[0]


def _row_to_meta_dict(row) -> Dict[str, Any]:
    '''把 manifest 的一行（Series）转成类似 parse_msp_and_plot.rec 的字段字典，供 plot 复用样式。'''
    out: Dict[str, Any] = {}
    key_map = [
        ("name", "name"), ("smiles", "smiles"), ("formula", "formula"),
        ("db_no", "db_no"), ("inchikey", "inchikey"), ("inchi", "inchi"),
        ("mw", "mw"), ("precursor_mz", "precursor_mz"),
        ("precursor_type", "precursor_type"), ("ion_mode", "ion_mode"),
        ("spectrum_type", "spectrum_type"), ("instrument", "instrument"),
        ("instrument_type", "instrument_type"),
        ("collision_energy", "collision_energy"), ("contributor", "contributor"),
    ]
    for dst, src in key_map:
        if src in row.index:
            v = row[src]
            if v is None:
                continue
            if isinstance(v, float) and np.isnan(v):
                continue
            if isinstance(v, str) and not v:
                continue
            out[dst] = v
    if "precursor_mz" in out:
        try:
            out["precursor_mz"] = float(out["precursor_mz"])
        except (TypeError, ValueError):
            out.pop("precursor_mz", None)
    return out


def plot(
    df: pd.DataFrame,
    save_path: Optional[str] = None,
    show: bool = False,
    manifest_row: Optional[Any] = None,
    dataset_name: Optional[str] = None,
    uuid: Optional[str] = None,
    figsize=(18, 4.6),
    title_extra: Optional[str] = None,
):
    '''
    绘制质谱图（样式与 parse_msp_and_plot.plot_msp_spectrum 完全一致）

    Parameters
    ----------
    df : DataFrame, 来自 read_parquet_back / get_df，包含 mz_list, ms_relative_intensity_list 两列
    save_path : str or None
        - None（默认）：自动保存到 temp/<uuid>.png
        - str  : 指定完整路径
    manifest_row : pd.Series or None
        若提供，则从其中取 name/smiles/precursor_mz/... 作为标题信息。
        也可以不传 manifest_row，改传 dataset_name + uuid 自动查 manifest。
    dataset_name / uuid : str or None
        当 save_path 为 None 时需要 uuid；当 manifest_row 为 None 且需要标题信息时也会用到。
    '''
    if df is None or len(df) == 0:
        raise ValueError("plot() 收到空 DataFrame")

    row0 = df.iloc[0]
    mz = np.asarray(row0["mz_list"], dtype=np.float64).reshape(-1)
    ri = np.asarray(row0["ms_relative_intensity_list"], dtype=np.float64).reshape(-1)
    if len(mz) == 0 or len(ri) == 0:
        raise ValueError("该 parquet 记录没有峰数据")

    # 1) 标题/meta：优先 manifest_row；其次 dataset_name + uuid 查表
    meta: Dict[str, Any] = {}
    if manifest_row is not None:
        meta = _row_to_meta_dict(manifest_row)
    elif dataset_name and uuid:
        mrow = _lookup_manifest_row(dataset_name, uuid)
        if mrow is not None:
            meta = _row_to_meta_dict(mrow)

    # 2) 决定 uuid（用于默认保存文件名）
    if not uuid and "file_uuid" in row0.index:
        uuid = row0["file_uuid"]
    if not uuid and manifest_row is not None and "uuid" in getattr(manifest_row, "index", []):
        uuid = manifest_row["uuid"]

    # --- 以下完全对齐 parse_msp_and_plot.plot_msp_spectrum ---
    y_max = float(np.max(ri)) if len(ri) else 0.0
    if y_max > 0:
        rel = ri / y_max * 100.0
    else:
        rel = ri.astype(np.float64)

    fig, ax = plt.subplots(figsize=figsize)
    ax.vlines(mz, ymin=0, ymax=rel, colors="#1f4e79", linewidths=0.9, alpha=0.95)

    prec = meta.get("precursor_mz")
    if prec is not None and not np.isnan(prec):
        ax.axvline(prec, color="#c0392b", linestyle=":", linewidth=1.1, alpha=0.8,
                   label=f"Precursor m/z = {prec:.6f}")

    ax.set_xlabel("m/z", fontsize=11)
    ax.set_ylabel("Relative Intensity (%)", fontsize=11)

    title_parts = []
    if meta.get("name"):
        title_parts.append(f"Name: {meta['name']}\n")
    if meta.get("smiles"):
        title_parts.append(f"SMILES: {meta['smiles']}\n")
    if meta.get("db_no"):
        title_parts.append(f"DB#: {meta['db_no']}")
    sub_parts = []
    if meta.get("precursor_type"):
        sub_parts.append(f"{meta['precursor_type']}")
    if meta.get("ion_mode"):
        sub_parts.append(f"mode={meta['ion_mode']}")
    if meta.get("collision_energy"):
        sub_parts.append(f"CE={meta['collision_energy']}")
    if meta.get("instrument_type"):
        sub_parts.append(f"{meta['instrument_type']}")
    if sub_parts:
        title_parts.append("  |  ".join(sub_parts))
    if title_extra:
        title_parts.append(title_extra)
    title = _join_title_parts(title_parts)
    if not title:
        title = "MS Spectrum (from parquet)"

    # 长标题折行：按最近的空格位置折，折行后行首不插入 " — "
    lines = title.split("\n")
    folded_lines = []
    for line in lines:
        while len(line) > 95:
            cut = line.rfind(" ", 0, 95)
            if cut <= 0:
                break
            folded_lines.append(line[:cut])
            line = line[cut + 1:]   # 跳过被替换的那个空格 -> 下一行行首不会是空格/破折号
        folded_lines.append(line)
    title = "\n".join(folded_lines)

    ax.set_title(title, fontsize=10)

    if len(rel) >= 1:
        top_idx = np.argsort(rel)[-5:][::-1]
        already = set()
        for idx in top_idx:
            m = float(mz[idx])
            r = float(rel[idx])
            if any(abs(m - a) < 1e-4 for a in already):
                continue
            already.add(m)
            ax.annotate(f"{m:.3f}", xy=(m, r), xytext=(0, 5), textcoords="offset points",
                        fontsize=8, ha="center", color="#2c3e50")

    ax.set_ylim(bottom=0, top=105)
    ax.margins(x=0.01)                # 收窄默认的横向 5% 留白
    ax.grid(alpha=0.22, linestyle="--")
    if prec is not None and not np.isnan(prec):
        ax.legend(fontsize=9, loc="upper right")
    fig.tight_layout(pad=0.35)

    # --- 保存路径：默认 temp/<uuid>.png ---
    if save_path is None:
        if not uuid:
            raise ValueError(
                "save_path=None 时需要 uuid 才能生成 temp/<uuid>.png。"
                "请在调用 plot(..., uuid=...) 或确保 df 含 file_uuid 列 / 提供 manifest_row。"
            )
        Path(TEMP_DIR).mkdir(parents=True, exist_ok=True)
        save_path = os.path.normpath(os.path.join(TEMP_DIR, f"{uuid}.png"))

    Path(save_path).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(save_path, dpi=110, bbox_inches="tight", pad_inches=0.03)
    print(f"[plot] saved => {save_path}")
    if show:
        plt.show(block=True)
    if not show:
        plt.close(fig)
    return save_path


def plot_by_name(dataset_name, name, show=False, title_extra=None):
    '''按 dataset + 物质名直接画图，返回 png 路径。'''
    uuid = read_csv_to_get_file_uuid(dataset_name, name)
    if uuid is None:
        raise KeyError(f"在 dataset={dataset_name} 中未找到 name={name!r}")
    df = get_df(dataset_name, name)
    mrow = _lookup_manifest_row(dataset_name, uuid)
    return plot(df, manifest_row=mrow, dataset_name=dataset_name, uuid=uuid,
                show=show, title_extra=title_extra, save_path=f"temp/MS_spectrum/MS/{uuid}.png")


if __name__ == "__main__":
    plot_by_name("MassBank", "Zapotinin")

