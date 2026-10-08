import os
import re
import sys
from pathlib import Path
from typing import Optional, Dict, List, Tuple, Union

import numpy as np
import matplotlib.pyplot as plt


BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))


def _join_title_parts(title_parts):
    '''
    组合标题 parts：
    - 末尾带 \n 的字符串（Name: xxx\n / SMILES: xxx\n）独立成一行
    - 其余 one-liner 用 " — " 拼接成尾行
    - 任何换行后的行首都不会出现 " — " 或 "-"
    '''
    if not title_parts:
        return ""
    lines_w_break = [p for p in title_parts if "\n" in str(p)]
    one_liners   = [str(p).strip() for p in title_parts if "\n" not in str(p) and str(p).strip()]
    tail = " — ".join(one_liners)
    head = "".join(lines_w_break)
    title = head + tail
    return title.rstrip("\n")


DEFAULT_MSP_PATH = (
    BASE_DIR.parent / "LC-MS-data" / "data" / "MassBank_EU" / "MassBank_NISTformat.msp"
)
FALLBACK_MSP_PATH = (
    BASE_DIR / "_downloads" / "MassBank_EU" / "MassBank_NISTformat.msp"
)


def _parse_meta_line(line: str) -> Optional[Tuple[str, str]]:
    line = line.rstrip("\r\n\t ")
    if not line:
        return None
    m = re.match(r"^([A-Za-z][\w \-/#]*?)\s*:\s*(.*)$", line)
    if not m:
        return None
    key = m.group(1).strip()
    value = m.group(2).strip()
    return key, value


def parse_single_msp_record(text_or_record: Union[str, List[str]]) -> Optional[Dict]:
    """
    解析单条 MSP 记录（纯文本行 list 或 一个 str，已经是完整 record，不含 Name: 之外的其他开头行）。
    不兼容多 record；多 record 外面用 iter_msp_records 分好再传。
    """
    if isinstance(text_or_record, str):
        lines = text_or_record.splitlines()
    else:
        lines = list(text_or_record)
    meta: Dict[str, List[str]] = {}
    peaks: List[Tuple[float, float]] = []
    in_peaks = False
    num_peaks_declared: Optional[int] = None

    # 合并 多条同名 key 为 list（常见 Synon、SMILES、InChIKey 可能重复）
    for ln in lines:
        stripped = ln.strip()
        if not stripped:
            continue
        if re.match(r"^[\-+]?\d+(\.\d+)?([eE][\-+]?\d+)?\s+[\-+]?\d+(\.\d+)?([eE][\-+]?\d+)?", stripped):
            in_peaks = True
            # 峰行：m/z <space> intensity [其他注释忽略]，可能有 tab
            parts = re.split(r"[\s,;\t]+", stripped)
            if len(parts) >= 2:
                try:
                    mz = float(parts[0])
                    intensity = float(parts[1])
                    peaks.append((mz, intensity))
                except ValueError:
                    pass
            continue
        if in_peaks:
            # 已经进入峰段又遇到非峰行，通常是记录结束或者新的 Meta 行（少见）；按 Meta 再试一次
            kv = _parse_meta_line(ln)
            if kv is not None:
                k, v = kv
                k_l = k.lower().replace(" ", "")
                if k_l == "numpeaks":
                    try:
                        num_peaks_declared = int(v)
                    except ValueError:
                        pass
                meta.setdefault(k, []).append(v)
                in_peaks = False
            continue
        kv = _parse_meta_line(ln)
        if kv is None:
            continue
        k, v = kv
        k_l = k.lower().replace(" ", "")
        if k_l == "numpeaks":
            try:
                num_peaks_declared = int(v)
            except ValueError:
                pass
        meta.setdefault(k, []).append(v)

    if not meta and not peaks:
        return None

    def _first(key_candidates, default=None):
        for k in key_candidates:
            vs = meta.get(k) or meta.get(k.upper()) or meta.get(k.lower())
            if vs:
                return vs[0]
        return default

    name = _first(["Name", "NAME", "name"])
    accession = _first(["DB#", "DB# ", "DB #", "Accession", "DB_NUMBER", "id"])
    inchikey = _first(["InChIKey", "INCHIKEY", "InChiKey"])
    smiles = _first(["SMILES", "Smiles", "smiles"])
    inchi = _first(["InChI", "INCHI", "InChi"])
    formula = _first(["Formula", "FORMULA", "MolecularFormula"])
    try:
        mw = float(_first(["MW", "Mw", "ExactMass", "EXACTMASS", "MolecularWeight"], np.nan))
    except (TypeError, ValueError):
        mw = np.nan
    precursor_mz = np.nan
    for key in ["PrecursorMZ", "PRECURSORMZ", "PrecursorMZ_Theory", "PrecursorM/z", "Precursor m/z", "Parent"]:
        v = _first([key])
        if v is not None:
            try:
                precursor_mz = float(v)
                break
            except (TypeError, ValueError):
                continue
    precursor_type = _first(["Precursor_type", "PRECURSORTYPE", "Precursor type", "Ionization Mode"])
    ion_mode = _first(["Ion_mode", "ION_MODE", "Ion mode", "Polarity"])
    spectrum_type = _first(["Spectrum_type", "SPECTRUM_TYPE", "MS_Level", "Spectrum type"])
    instrument = _first(["Instrument", "INSTRUMENT", "Instrument Name"])
    instrument_type = _first(["Instrument_type", "INSTRUMENT_TYPE", "Instrument Type"])
    collision_energy = _first(["Collision_energy", "COLLISION_ENERGY", "Collision energy", "CollisionEnergy", "CE"])
    contributor = _first(["Authors", "Contributor", "Origin", "Submitter", "License"])

    mz_arr = np.array([p[0] for p in peaks], dtype=np.float64) if peaks else np.array([], dtype=np.float64)
    int_arr = np.array([p[1] for p in peaks], dtype=np.float64) if peaks else np.array([], dtype=np.float64)
    # 按 m/z 升序（MSP 有时无序）
    if len(mz_arr) > 0:
        order = np.argsort(mz_arr, kind="mergesort")
        mz_arr = mz_arr[order]
        int_arr = int_arr[order]

    # Name: 行 / meta 行都没有时按 peaks 数量记
    if name is None and len(peaks) == 0:
        return None

    return {
        "meta": meta,
        "name": name,
        "db_no": accession,
        "inchikey": inchikey,
        "smiles": smiles,
        "inchi": inchi,
        "formula": formula,
        "mw": mw,
        "precursor_mz": precursor_mz,
        "precursor_type": precursor_type,
        "ion_mode": ion_mode,
        "spectrum_type": spectrum_type,
        "instrument": instrument,
        "instrument_type": instrument_type,
        "collision_energy": collision_energy,
        "contributor": contributor,
        "num_peaks_declared": num_peaks_declared,
        "num_peaks_parsed": int(len(mz_arr)),
        "mz": mz_arr,
        "intensity": int_arr,
    }


def iter_msp_records(msp_path: Union[str, Path], max_records: Optional[int] = None):
    """
    迭代 yield 每一条 MSP record（每次返回一个 dict，使用 parse_single_msp_record 解析）。
    - Name: 开头是一条 record 的起点；
    - 遇到下一个 Name: 或 EOF 即结束；
    """
    path = Path(msp_path)
    if not path.exists():
        raise FileNotFoundError(f"MSP 文件不存在: {path}")
    current_lines: List[str] = []
    count = 0
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for raw in f:
            line = raw.rstrip("\r\n")
            if line.lstrip().startswith("Name:"):
                if current_lines:
                    rec = parse_single_msp_record(current_lines)
                    if rec is not None:
                        count += 1
                        yield rec
                        if max_records is not None and count >= max_records:
                            return
                    current_lines = []
            current_lines.append(line)
        # flush last record
        if current_lines:
            rec = parse_single_msp_record(current_lines)
            if rec is not None:
                count += 1
                yield rec
                if max_records is not None and count >= max_records:
                    return


def resolve_default_msp() -> Path:
    for p in (DEFAULT_MSP_PATH, FALLBACK_MSP_PATH):
        if Path(p).exists():
            return Path(p)
    raise FileNotFoundError(
        "未找到默认 MSP 文件，请手动传入 msp_path。"
        f" 尝试过：{DEFAULT_MSP_PATH}  与  {FALLBACK_MSP_PATH}"
    )


def plot_msp_spectrum(
    rec: Dict,
    save_path: Optional[Union[str, Path]] = None,
    show: bool = False,
    figsize: Tuple[float, float] = (10.5, 4.6),
    title_extra: Optional[str] = None,
):
    """
    质谱经典"柱状图"显示：每个 (m/z, intensity) 一条 0→intensity 的竖线。
    - 若 intensity 最大值 > 0，则把 y 轴归一化成 0~100%（相对丰度）
    - 标注 precursor m/z 的虚线
    - 标题显示：Name / DB# / Precursor (mode, CE, Instr_type)
    """
    mz = rec["mz"]
    intensity = rec["intensity"]
    if len(mz) == 0:
        raise ValueError("该 MSP 记录没有峰数据")

    y_max = float(np.max(intensity))
    if y_max > 0:
        rel = intensity / y_max * 100.0
    else:
        rel = intensity

    fig, ax = plt.subplots(figsize=figsize)
    # 用 vlines 画竖线（match_MS.py 里是 line plot，这里改成经典质谱 stick）
    ax.vlines(mz, ymin=0, ymax=rel, colors="#1f4e79", linewidths=0.9, alpha=0.95)
    if rec.get("precursor_mz") is not None and not np.isnan(rec["precursor_mz"]):
        ax.axvline(rec["precursor_mz"], color="#c0392b", linestyle=":", linewidth=1.1, alpha=0.8,
                   label=f'Precursor m/z = {rec["precursor_mz"]:.6f}')

    ax.set_xlabel("m/z", fontsize=11)
    ax.set_ylabel("Relative Intensity (%)", fontsize=11)

    title_parts = []
    if rec.get("name"):
        title_parts.append(f"Name: {rec['name']}\n")
    if rec.get("smiles"):
        title_parts.append(f"SMILES: {rec['smiles']}\n")
    if rec.get("db_no"):
        title_parts.append(f"DB#: {rec['db_no']}")
    sub_parts = []
    if rec.get("precursor_type"):
        sub_parts.append(f"{rec['precursor_type']}")
    if rec.get("ion_mode"):
        sub_parts.append(f"mode={rec['ion_mode']}")
    if rec.get("collision_energy"):
        sub_parts.append(f"CE={rec['collision_energy']}")
    if rec.get("instrument_type"):
        sub_parts.append(f"{rec['instrument_type']}")
    if sub_parts:
        title_parts.append("  |  ".join(sub_parts))
    if title_extra:
        title_parts.append(title_extra)
    title = _join_title_parts(title_parts)
    if not title:
        title = "MSP Spectrum"

    # 长标题折行：按"最近的空格"截断，折行后行首不会出现空格或破折号
    lines = title.split("\n")
    folded_lines = []
    for line in lines:
        while len(line) > 95:
            cut = line.rfind(" ", 0, 95)
            if cut <= 0:
                break
            folded_lines.append(line[:cut])
            line = line[cut + 1:]   # 跳过那个空格，下一行行首干净
        folded_lines.append(line)
    title = "\n".join(folded_lines)

    ax.set_title(title, fontsize=10)

    # 标注最高 5 个峰的 m/z（更有信息量）
    if len(rel) >= 1:
        top_idx = np.argsort(rel)[-5:][::-1]
        already = set()
        for idx in top_idx:
            m = float(mz[idx])
            r = float(rel[idx])
            # 去重：避免和 precursor 几乎同一位置重复写
            if any(abs(m - a) < 1e-4 for a in already):
                continue
            already.add(m)
            ax.annotate(f"{m:.3f}", xy=(m, r), xytext=(0, 5), textcoords="offset points",
                        fontsize=8, ha="center", color="#2c3e50")

    ax.set_ylim(bottom=0, top=105)
    ax.grid(alpha=0.22, linestyle="--")
    if rec.get("precursor_mz") is not None and not np.isnan(rec["precursor_mz"]):
        ax.legend(fontsize=9, loc="upper right")
    fig.tight_layout()

    if save_path:
        Path(save_path).parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(save_path, dpi=110, bbox_inches="tight")
        print(f"[plot] saved => {save_path}")
    if show:
        plt.show(block=True)
    if not show:
        plt.close(fig)
    return fig, ax


if __name__ == "__main__":
    MSP_FILE = resolve_default_msp()
    print(f"[main] MSP 文件：{MSP_FILE}")
    print("[main] 解析第 1 条记录 ...")
    first_rec = None
    for i, rec in enumerate(iter_msp_records(MSP_FILE, max_records=3)):
        if i == 0:
            first_rec = rec
        print(f"  [{i+1}] {rec.get('name') or '(no name)':50s}  "
              f"DB#={rec.get('db_no')}  "
              f"PrecMZ={rec.get('precursor_mz')}  "
              f"mode={rec.get('ion_mode')}  "
              f"CE={rec.get('collision_energy')}  "
              f"peaks(declared/parsed)={rec.get('num_peaks_declared')}/{rec.get('num_peaks_parsed')}")

    if first_rec is None:
        print("[main] 没解析到任何记录，终止")
        sys.exit(1)

    out_png = BASE_DIR / "test" / "ms_peak_plots" / "massbank_eu_record_000_mevastatin.png"
    print(f"[main] 生成质谱图 -> {out_png}")
    plot_msp_spectrum(first_rec, save_path=out_png, show=False)

    print(f"[main] 完成。请在 IDE 中打开图片预览：{out_png}")
