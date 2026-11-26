import os
import sys
import uuid
import json
import numpy as np
import pandas as pd
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from tool.parse_msp_and_plot import iter_msp_records

DEFAULT_MSP_PATH = (
    BASE_DIR.parent / "LC-MS-data" / "data" / "MassBank_EU" / "MassBank_NISTformat.msp"
)
OUTPUT_ROOT = BASE_DIR / "dataset" / "MassBank"
PQT_DIR = OUTPUT_ROOT / "PQT"
MANIFEST_PATH = OUTPUT_ROOT / "manifest.csv"

DEFAULT_MZ_INT_THRESHOLD_RATIO = 0.001     # 0.1% 基峰：原 2% 会把"弱分子离子"的 M+1 同位素卫星一并滤掉，导致共轭分析拿不到 M+1 证据


def filter_ms_peaks(mz_arr, int_arr, intensity_ratio=DEFAULT_MZ_INT_THRESHOLD_RATIO):
    if len(int_arr) == 0:
        return np.array([], dtype=np.float32), np.array([], dtype=np.float32)
    int_arr = np.asarray(int_arr, dtype=np.float32)
    mz_arr = np.asarray(mz_arr, dtype=np.float32)
    max_int = float(int_arr.max())
    if max_int <= 0:
        return np.array([], dtype=np.float32), np.array([], dtype=np.float32)
    threshold = max_int * intensity_ratio
    mask = int_arr >= threshold
    mz_sel = mz_arr[mask]
    int_sel = int_arr[mask]
    rel_int_sel = int_sel / max_int
    return mz_sel, rel_int_sel.astype(np.float32)


def _is_ms1_record(rec) -> bool:
    st = (rec.get("spectrum_type") or "").strip().upper().replace(" ", "").replace("_", "")
    return st == "MS"


def _meta_to_jsonable(meta):
    out = {}
    for k, v in meta.items():
        if isinstance(v, list):
            out[k] = [str(x) for x in v]
        else:
            out[k] = str(v)
    return out


def process_msp_to_parquet(
    msp_path=DEFAULT_MSP_PATH,
    pqt_dir=PQT_DIR,
    manifest_path=MANIFEST_PATH,
    intensity_ratio=DEFAULT_MZ_INT_THRESHOLD_RATIO,
    max_records=None,
):
    msp_path = Path(msp_path)
    pqt_dir = Path(pqt_dir)
    manifest_path = Path(manifest_path)
    pqt_dir.mkdir(parents=True, exist_ok=True)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)

    manifest_rows = []
    total_seen = 0
    ms1_seen = 0
    saved = 0
    skipped_no_peaks = 0

    for rec in iter_msp_records(msp_path, max_records=max_records):
        total_seen += 1
        if not _is_ms1_record(rec):
            continue
        ms1_seen += 1

        mz_raw = rec.get("mz")
        int_raw = rec.get("intensity")
        if mz_raw is None or len(mz_raw) == 0:
            skipped_no_peaks += 1
            continue

        mz_sel, rel_int_sel = filter_ms_peaks(mz_raw, int_raw, intensity_ratio=intensity_ratio)
        if len(mz_sel) == 0:
            skipped_no_peaks += 1
            continue

        file_uuid = str(uuid.uuid4())
        pqt_file_name = file_uuid + ".parquet"
        pqt_out = pqt_dir / pqt_file_name

        row_for_pqt = {
            "file_uuid": file_uuid,
            "raw_original_name": rec.get("name") or "",
            "category_label": "MassBank_EU_MS1",
            "source_file": msp_path.name,
            "peak_ms1_index": 0,
            "rt_min": np.nan,
            "tic_relative_abundance": np.nan,
            "num_ms_peaks": int(len(mz_sel)),
            "mz_list": mz_sel.tobytes(),
            "ms_relative_intensity_list": rel_int_sel.tobytes(),
        }
        df_single = pd.DataFrame([row_for_pqt])
        df_single.to_parquet(pqt_out, index=False)

        manifest_rows.append({
            "uuid": file_uuid,
            "parquet_file": pqt_file_name,
            "meta": json.dumps(_meta_to_jsonable(rec.get("meta", {})), ensure_ascii=False),
            "name": rec.get("name") or "",
            "db_no": rec.get("db_no") or "",
            "smiles": rec.get("smiles") or "",
            "formula": rec.get("formula") or "",
            "inchikey": rec.get("inchikey") or "",
            "inchi": rec.get("inchi") or "",
            "mw": "" if (rec.get("mw") is None or (isinstance(rec.get("mw"), float) and rec.get("mw") != rec.get("mw"))) else rec.get("mw"),
            "precursor_mz": "" if (rec.get("precursor_mz") is None or (isinstance(rec.get("precursor_mz"), float) and rec.get("precursor_mz") != rec.get("precursor_mz"))) else rec.get("precursor_mz"),
            "precursor_type": rec.get("precursor_type") or "",
            "ion_mode": rec.get("ion_mode") or "",
            "spectrum_type": rec.get("spectrum_type") or "",
            "instrument": rec.get("instrument") or "",
            "instrument_type": rec.get("instrument_type") or "",
            "collision_energy": rec.get("collision_energy") or "",
            "contributor": rec.get("contributor") or "",
            "num_peaks_declared": rec.get("num_peaks_declared") if rec.get("num_peaks_declared") is not None else "",
            "num_peaks_parsed": rec.get("num_peaks_parsed"),
            "num_peaks_stored": int(len(mz_sel)),
        })

        saved += 1
        if saved % 2000 == 0:
            print(f"  [progress] 已处理 {total_seen} 条总记录 / MS1={ms1_seen} / 已保存={saved} ...")

    manifest_df = pd.DataFrame(manifest_rows)
    manifest_df.to_csv(manifest_path, index=False, encoding="utf-8-sig")

    print()
    print(f"========== 处理完成 ==========")
    print(f"总扫描记录数: {total_seen}")
    print(f"MS1 记录数（spectrum_type='MS'）: {ms1_seen}")
    print(f"成功保存 Parquet 文件数: {saved}")
    print(f"跳过（无峰）: {skipped_no_peaks}")
    print(f"Parquet 目录: {pqt_dir}")
    print(f"Manifest CSV: {manifest_path}")
    print(f"Manifest 列: {list(manifest_df.columns)}")
    if len(manifest_df) > 0:
        print(f"\nManifest 前 3 行预览:")
        preview_cols = ["uuid", "name", "smiles", "formula", "ion_mode", "num_peaks_stored"]
        print(manifest_df[preview_cols].head(3).to_string(index=False))
    return manifest_path, pqt_dir, saved


def read_single_pqt_for_verify(pqt_path):
    df = pd.read_parquet(pqt_path)
    row = df.iloc[0]
    mz = np.frombuffer(row["mz_list"], dtype=np.float32)
    ri = np.frombuffer(row["ms_relative_intensity_list"], dtype=np.float32)
    return df, mz, ri


if __name__ == "__main__":
    manifest, pqt_dir, n = process_msp_to_parquet()

    if n > 0:
        first_file = sorted(pqt_dir.glob("*.parquet"))[0]
        print(f"\n========== 验证读取 {first_file.name} ==========")
        df, mz, ri = read_single_pqt_for_verify(first_file)
        print(df.dtypes)
        print()
        print(df[["file_uuid", "raw_original_name", "num_ms_peaks", "source_file"]].to_string(index=False))
        print(f"\nmz_list 长度={len(mz)}  前5个 = {mz[:5]}")
        print(f"ms_relative_intensity_list 长度={len(ri)}  前5个 = {ri[:5]}")
