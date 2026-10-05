import os
import sys
import numpy as np
import pyopenms as oms
import pandas as pd

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from tool.scan_mzML import get_RAT, handle_RAT, get_peak_list

DEFAULT_PQT_DIR = os.path.join(BASE_DIR, "dataset", "fromLab", "PQT")
DEFAULT_MZ_INT_THRESHOLD_RATIO = 0.02


def load_ms1_by_index(mzml_path):
    exp = oms.MSExperiment()
    oms.MzMLFile().load(mzml_path, exp)
    ms1_spectra = []
    for spectrum in exp:
        if spectrum.getMSLevel() == 1:
            rt_min = spectrum.getRT() / 60.0
            mz, intensity = spectrum.get_peaks()
            ms1_spectra.append({
                "rt_min": rt_min,
                "mz": np.asarray(mz, dtype=np.float32),
                "intensity": np.asarray(intensity, dtype=np.float32),
            })
    return ms1_spectra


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


def process_single_file(mzml_path,
                        peak_window_size=57,
                        mz_intensity_ratio=DEFAULT_MZ_INT_THRESHOLD_RATIO,
                        baseline_window=13,
                        file_uuid=None,
                        raw_original_name=None,
                        category_label=None):
    mzml_path = os.path.abspath(mzml_path)
    file_name = os.path.basename(mzml_path)

    tick, raw_rel_ab = zip(*get_RAT(mzml_path, MS_level=1))
    tick = list(tick)
    raw_rel_ab = list(raw_rel_ab)

    from tool.scan_mzML import handle_RAT as _handle_RAT

    _tick_arr, _int_arr = zip(*_handle_RAT(list(zip(tick, raw_rel_ab))))

    peak_indices = get_peak_list(list(zip(tick, raw_rel_ab)), intence=peak_window_size)

    ms1_spectra = load_ms1_by_index(mzml_path)

    rows = []
    for pk_idx in peak_indices:
        if pk_idx < 0 or pk_idx >= len(ms1_spectra):
            continue
        spec = ms1_spectra[pk_idx]
        rt = float(spec["rt_min"])
        rel_abundance_at_peak = float(_int_arr[pk_idx]) if pk_idx < len(_int_arr) else 0.0

        mz_sel, rel_int_sel = filter_ms_peaks(
            spec["mz"], spec["intensity"],
            intensity_ratio=mz_intensity_ratio
        )

        row = {
            "file_uuid": file_uuid if file_uuid is not None else "",
            "raw_original_name": raw_original_name if raw_original_name is not None else file_name,
            "category_label": category_label if category_label is not None else "",
            "source_file": file_name,
            "peak_ms1_index": int(pk_idx),
            "rt_min": round(rt, 6),
            "tic_relative_abundance": round(rel_abundance_at_peak, 6),
            "num_ms_peaks": int(len(mz_sel)),
            "mz_list": mz_sel.tobytes(),
            "ms_relative_intensity_list": rel_int_sel.tobytes(),
        }
        rows.append(row)

    df = pd.DataFrame(rows)
    return df


def process_folder(input_folder,
                   output_dir=DEFAULT_PQT_DIR,
                   peak_window_size=57,
                   mz_intensity_ratio=DEFAULT_MZ_INT_THRESHOLD_RATIO,
                   output_file_name=None,
                   per_file_meta=None):
    """
    :param per_file_meta: dict, key = mzml 文件名 (如 "abc123.mzML")
                          value = {"file_uuid": str,
                                   "raw_original_name": str,
                                   "category_label": str}
    """
    os.makedirs(output_dir, exist_ok=True)
    input_folder = os.path.abspath(input_folder)
    if per_file_meta is None:
        per_file_meta = {}

    mzml_files = []
    for fn in os.listdir(input_folder):
        if fn.lower().endswith(".mzml"):
            mzml_files.append(os.path.join(input_folder, fn))
    mzml_files.sort()

    all_dfs = []
    for fp in mzml_files:
        bn = os.path.basename(fp)
        print(f"[process_folder] 处理: {bn}")
        meta = per_file_meta.get(bn, {})
        try:
            df = process_single_file(
                fp,
                peak_window_size=peak_window_size,
                mz_intensity_ratio=mz_intensity_ratio,
                file_uuid=meta.get("file_uuid"),
                raw_original_name=meta.get("raw_original_name"),
                category_label=meta.get("category_label"),
            )
            all_dfs.append(df)
            print(f"  -> 提取了 {len(df)} 个峰"
                  + (f"  uuid={meta.get('file_uuid','?')[:8]}" if meta else ""))
        except Exception as e:
            print(f"  -> 处理失败: {e}")

    if len(all_dfs) == 0:
        print("[process_folder] ⚠️  没有成功处理任何文件")
        return None

    merged_df = pd.concat(all_dfs, ignore_index=True)

    if output_file_name is None:
        output_file_name = "lcms_peak_dataset.parquet"
    if not output_file_name.lower().endswith(".parquet"):
        output_file_name += ".parquet"

    out_path = os.path.join(output_dir, output_file_name)
    merged_df.to_parquet(out_path, index=False)
    print(f"[process_folder] 已保存 Parquet: {out_path}")
    print(f"  总行数: {len(merged_df)}  列: {list(merged_df.columns)}")
    return out_path


def read_parquet_back(parquet_path):
    df = pd.read_parquet(parquet_path)

    def _decode(col):
        if isinstance(col, (bytes, bytearray)):
            return np.frombuffer(col, dtype=np.float32)
        return col

    df["mz_list"] = df["mz_list"].apply(_decode)
    df["ms_relative_intensity_list"] = df["ms_relative_intensity_list"].apply(_decode)
    return df


if __name__ == "__main__":
    TEST_MZML_DIR = os.path.join(BASE_DIR, "test_file")
    out = process_folder(
        TEST_MZML_DIR,
        output_dir=DEFAULT_PQT_DIR,
        peak_window_size=57,
        mz_intensity_ratio=0.02,
        output_file_name="test_peak_dataset.parquet",
    )

    if out and os.path.exists(out):
        df2 = read_parquet_back(out)
        print("\n=== 读取验证 ===")
        print(df2.dtypes)
        print(df2[["source_file", "peak_ms1_index", "rt_min",
                   "tic_relative_abundance", "num_ms_peaks"]].head())
        if len(df2) > 0:
            row = df2.iloc[0]
            mz = row["mz_list"]
            ri = row["ms_relative_intensity_list"]
            print(f"\n第 0 行示例:")
            print(f"  mz_list 长度 = {len(mz)}  前5个 = {mz[:5]}")
            print(f"  ms_relative_intensity_list 长度 = {len(ri)}  前5个 = {ri[:5]}")
