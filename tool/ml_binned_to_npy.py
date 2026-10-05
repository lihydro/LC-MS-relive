import os
import sys
import json
import numpy as np
import pyopenms as oms

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

DEFAULT_NPY_DIR = os.path.join(BASE_DIR, "dataset", "fromLab", "NPY")

DEFAULT_MZ_MIN = 50.0
DEFAULT_MZ_MAX = 2000.0
DEFAULT_BIN_WIDTH = 0.01


def load_ms1_data(mzml_path):
    exp = oms.MSExperiment()
    oms.MzMLFile().load(mzml_path, exp)
    rt_list = []
    mz_list = []
    int_list = []
    for spectrum in exp:
        if spectrum.getMSLevel() == 1:
            rt_min = spectrum.getRT() / 60.0
            mz, intensity = spectrum.get_peaks()
            rt_list.append(float(rt_min))
            mz_list.append(np.asarray(mz, dtype=np.float32))
            int_list.append(np.asarray(intensity, dtype=np.float32))
    return rt_list, mz_list, int_list


def infer_mz_range_from_folder(input_folder, quantile=1.0):
    input_folder = os.path.abspath(input_folder)
    mzml_files = [
        os.path.join(input_folder, fn)
        for fn in os.listdir(input_folder)
        if fn.lower().endswith(".mzml")
    ]
    mins = []
    maxs = []
    for fp in mzml_files:
        try:
            exp = oms.MSExperiment()
            oms.MzMLFile().load(fp, exp)
            file_mins = []
            file_maxs = []
            for spectrum in exp:
                if spectrum.getMSLevel() == 1:
                    mz, _ = spectrum.get_peaks()
                    if len(mz) > 0:
                        file_mins.append(float(mz.min()))
                        file_maxs.append(float(mz.max()))
            if file_mins:
                if quantile < 1.0:
                    mins.append(np.quantile(file_mins, quantile))
                    maxs.append(np.quantile(file_maxs, 1.0 - quantile))
                else:
                    mins.append(min(file_mins))
                    maxs.append(max(file_maxs))
            print(f"  扫描 {os.path.basename(fp)}: "
                  f"观测 mz ∈ [{min(file_mins):.2f}, {max(file_maxs):.2f}]")
        except Exception as e:
            print(f"  [warn] 读取 {fp} 失败: {e}")

    if not mins or not maxs:
        print(f"[infer_mz_range] 没有观测到数据，使用默认范围")
        return DEFAULT_MZ_MIN, DEFAULT_MZ_MAX

    mz_min = float(min(mins))
    mz_max = float(max(maxs))
    mz_min = max(0.0, mz_min - 1.0)
    mz_max = mz_max + 1.0
    return mz_min, mz_max


def build_bin_edges(mz_min, mz_max, bin_width):
    mz_min = float(mz_min)
    mz_max = float(mz_max)
    bin_width = float(bin_width)
    if bin_width <= 0:
        raise ValueError("bin_width 必须为正数")
    if mz_max <= mz_min:
        raise ValueError("mz_max 必须大于 mz_min")

    n_bins = int(np.ceil((mz_max - mz_min) / bin_width))
    edges = mz_min + np.arange(n_bins + 1, dtype=np.float64) * bin_width
    centers = (edges[:-1] + edges[1:]) / 2.0
    return edges, centers.astype(np.float32)


def bin_one_spectrum(mz_arr, int_arr, bin_edges):
    if len(mz_arr) == 0 or len(int_arr) == 0:
        return np.zeros(len(bin_edges) - 1, dtype=np.float32)

    mz_arr = np.asarray(mz_arr, dtype=np.float64)
    int_arr = np.asarray(int_arr, dtype=np.float32)

    bin_indices = np.searchsorted(bin_edges, mz_arr, side="right") - 1
    n_bins = len(bin_edges) - 1
    valid = (bin_indices >= 0) & (bin_indices < n_bins)
    bin_indices = bin_indices[valid]
    int_arr = int_arr[valid]

    out = np.zeros(n_bins, dtype=np.float32)
    if len(bin_indices) > 0:
        order = np.argsort(bin_indices, kind="stable")
        idx_sorted = bin_indices[order]
        int_sorted = int_arr[order]
        unique_idx, start_idx = np.unique(idx_sorted, return_index=True)
        for i, pos in enumerate(unique_idx):
            s = start_idx[i]
            if i + 1 < len(start_idx):
                e = start_idx[i + 1]
            else:
                e = len(int_sorted)
            out[pos] = float(int_sorted[s:e].max())

    return out


def process_single_file(mzml_path, mz_min, mz_max, bin_width=DEFAULT_BIN_WIDTH,
                        apply_relative=False):
    bin_edges, bin_centers = build_bin_edges(mz_min, mz_max, bin_width)
    n_bins = len(bin_centers)

    rt_list, mz_list, int_list = load_ms1_data(mzml_path)
    n_scans = len(rt_list)

    feature_matrix = np.zeros((n_scans, n_bins), dtype=np.float32)
    for i in range(n_scans):
        feature_matrix[i, :] = bin_one_spectrum(mz_list[i], int_list[i], bin_edges)

    if apply_relative:
        row_max = feature_matrix.max(axis=1, keepdims=True)
        row_max[row_max <= 0] = 1.0
        feature_matrix = (feature_matrix / row_max).astype(np.float32)

    rt_arr = np.asarray(rt_list, dtype=np.float32)
    return rt_arr, bin_centers, feature_matrix


def process_folder(input_folder,
                   output_dir=DEFAULT_NPY_DIR,
                   mz_min=None,
                   mz_max=None,
                   bin_width=DEFAULT_BIN_WIDTH,
                   apply_relative_per_scan=False,
                   auto_infer_range=True):
    os.makedirs(output_dir, exist_ok=True)
    input_folder = os.path.abspath(input_folder)

    mzml_files = [
        (fn, os.path.join(input_folder, fn))
        for fn in sorted(os.listdir(input_folder))
        if fn.lower().endswith(".mzml")
    ]

    if len(mzml_files) == 0:
        print(f"[process_folder] ⚠️  {input_folder} 中未找到 .mzML 文件")
        return None

    if auto_infer_range and (mz_min is None or mz_max is None):
        print(f"[process_folder] 自动推断 m/z 范围...")
        inf_min, inf_max = infer_mz_range_from_folder(input_folder, quantile=0.0)
        if mz_min is None:
            mz_min = inf_min
        if mz_max is None:
            mz_max = inf_max
        print(f"  推断结果: mz_min={mz_min:.2f}, mz_max={mz_max:.2f}")
    else:
        mz_min = float(mz_min if mz_min is not None else DEFAULT_MZ_MIN)
        mz_max = float(mz_max if mz_max is not None else DEFAULT_MZ_MAX)

    bin_edges, bin_centers = build_bin_edges(mz_min, mz_max, bin_width)
    n_bins = len(bin_centers)
    print(f"[process_folder] bin 配置: "
          f"[{mz_min:.2f}, {mz_max:.2f}], width={bin_width}, n_bins={n_bins}")

    all_feature_matrices = []
    file_offsets = [0]
    all_rts = []
    source_file_names = []
    scan_index_in_file = []

    for fn, fp in mzml_files:
        print(f"  处理 {fn} ...")
        try:
            exp = oms.MSExperiment()
            oms.MzMLFile().load(fp, exp)
            file_ms1 = []
            rt_list = []
            ms1_idx_in_file = []
            ms1_counter = 0
            for spectrum in exp:
                if spectrum.getMSLevel() == 1:
                    rt_min = spectrum.getRT() / 60.0
                    mz, intensity = spectrum.get_peaks()
                    file_ms1.append((np.asarray(mz, dtype=np.float64),
                                     np.asarray(intensity, dtype=np.float32)))
                    rt_list.append(float(rt_min))
                    ms1_idx_in_file.append(ms1_counter)
                    ms1_counter += 1

            n_scans = len(file_ms1)
            feat = np.zeros((n_scans, n_bins), dtype=np.float32)
            for i in range(n_scans):
                mz_arr, int_arr = file_ms1[i]
                feat[i, :] = bin_one_spectrum(mz_arr, int_arr, bin_edges)

            if apply_relative_per_scan:
                row_max = feat.max(axis=1, keepdims=True)
                row_max[row_max <= 0] = 1.0
                feat = (feat / row_max).astype(np.float32)

            all_feature_matrices.append(feat)
            all_rts.extend(rt_list)
            source_file_names.extend([fn] * n_scans)
            scan_index_in_file.extend(ms1_idx_in_file)
            file_offsets.append(file_offsets[-1] + n_scans)
            print(f"    -> {n_scans} 个 MS1 扫描，特征矩阵 {feat.shape}")
        except Exception as e:
            print(f"    -> 处理失败: {e}")

    if len(all_feature_matrices) == 0:
        print("[process_folder] ⚠️  没有成功处理任何文件")
        return None

    final_matrix = np.concatenate(all_feature_matrices, axis=0).astype(np.float32)
    rt_arr = np.asarray(all_rts, dtype=np.float32)

    base_stem = "binned_feature_matrix"
    npy_path = os.path.join(output_dir, f"{base_stem}.npy")
    rt_path = os.path.join(output_dir, f"{base_stem}_rt.npy")
    mz_path = os.path.join(output_dir, f"{base_stem}_mz_centers.npy")
    meta_path = os.path.join(output_dir, f"{base_stem}_meta.json")

    np.save(npy_path, final_matrix)
    np.save(rt_path, rt_arr)
    np.save(mz_path, bin_centers)

    per_file = {}
    for i, (fn, _) in enumerate(mzml_files):
        s = file_offsets[i]
        e = file_offsets[i + 1]
        per_file[fn] = {"row_start": int(s), "row_end": int(e), "num_scans": int(e - s)}

    meta = {
        "shape": [int(final_matrix.shape[0]), int(final_matrix.shape[1])],
        "mz_min": float(mz_min),
        "mz_max": float(mz_max),
        "bin_width": float(bin_width),
        "n_bins": int(n_bins),
        "dtype": str(final_matrix.dtype),
        "apply_relative_per_scan": bool(apply_relative_per_scan),
        "per_file_row_ranges": per_file,
        "source_file": source_file_names,
        "scan_index_in_file": [int(x) for x in scan_index_in_file],
    }
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)

    print(f"\n[process_folder] 保存完成:")
    print(f"  特征矩阵 .npy : {npy_path}  shape={final_matrix.shape}")
    print(f"  RT 数组 .npy  : {rt_path}")
    print(f"  m/z 中心 .npy : {mz_path}")
    print(f"  元数据 .json  : {meta_path}")

    return {
        "feature_matrix_npy": npy_path,
        "rt_npy": rt_path,
        "mz_centers_npy": mz_path,
        "meta_json": meta_path,
        "shape": final_matrix.shape,
    }


def load_dataset(output_dir=DEFAULT_NPY_DIR, base_stem="binned_feature_matrix"):
    npy_path = os.path.join(output_dir, f"{base_stem}.npy")
    rt_path = os.path.join(output_dir, f"{base_stem}_rt.npy")
    mz_path = os.path.join(output_dir, f"{base_stem}_mz_centers.npy")
    meta_path = os.path.join(output_dir, f"{base_stem}_meta.json")

    X = np.load(npy_path)
    rt = np.load(rt_path)
    mz_centers = np.load(mz_path)
    with open(meta_path, "r", encoding="utf-8") as f:
        meta = json.load(f)
    return X, rt, mz_centers, meta


if __name__ == "__main__":
    TEST_MZML_DIR = os.path.join(BASE_DIR, "test_file")

    result = process_folder(
        TEST_MZML_DIR,
        output_dir=DEFAULT_NPY_DIR,
        bin_width=0.1,
        auto_infer_range=True,
        apply_relative_per_scan=False,
    )

    if result is not None:
        X, rt, mz, meta = load_dataset(output_dir=DEFAULT_NPY_DIR)
        print("\n=== 读取验证 ===")
        print(f"X shape: {X.shape}, dtype: {X.dtype}")
        print(f"RT range: [{rt.min():.3f}, {rt.max():.3f}] min  n_scans={len(rt)}")
        print(f"m/z centers range: [{mz.min():.2f}, {mz.max():.2f}]  n_bins={len(mz)}")
        print(f"每个扫描非零 bin 数(前5个):")
        for i in range(min(5, len(X))):
            print(f"  scan {i}: nz = {int((X[i] > 0).sum())}, max = {float(X[i].max()):.3f}")
        print("\n元数据 keys:", list(meta.keys()))
        print("per_file_row_ranges:", meta.get("per_file_row_ranges"))
