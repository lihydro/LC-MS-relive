import os
import sys
import csv
import uuid
import json
import time
from pathlib import Path

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from tool.raw_to_mzml import convert_single, DEFAULT_TRFP_EXE
from tool.ml_peak_to_parquet import process_folder as pqt_process_folder
from tool.ml_binned_to_npy import process_folder as npy_process_folder

DEFAULT_RAW_FOLDER = Path(r"E:\software\Project\LC-MS-data\患病")
DEFAULT_OUTPUT_ROOT = Path(BASE_DIR) / "dataset" / "fromLab"
DEFAULT_MZML_DIR = DEFAULT_OUTPUT_ROOT / "mzML"
DEFAULT_PQT_DIR = DEFAULT_OUTPUT_ROOT / "PQT"
DEFAULT_NPY_DIR = DEFAULT_OUTPUT_ROOT / "NPY"
DEFAULT_MANIFEST_CSV = DEFAULT_OUTPUT_ROOT / "manifest.csv"
DEFAULT_MANIFEST_JSON = DEFAULT_OUTPUT_ROOT / "manifest.json"

MANIFEST_COLUMNS = [
    "file_uuid",
    "raw_original_name",
    "raw_absolute_path",
    "category_label",
    "mzml_file_name",
    "mzml_absolute_path",
    "parquet_ok",
    "parquet_num_peaks",
    "npy_ok",
    "npy_row_start",
    "npy_row_end",
    "npy_num_scans",
    "status",
    "error_message",
    "processed_at",
    "raw_size_bytes",
]


def _ensure_dirs():
    DEFAULT_MZML_DIR.mkdir(parents=True, exist_ok=True)
    DEFAULT_PQT_DIR.mkdir(parents=True, exist_ok=True)
    DEFAULT_NPY_DIR.mkdir(parents=True, exist_ok=True)
    DEFAULT_OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)


def _category_from_path(raw_path: Path, override=None):
    if override:
        return override
    parent = raw_path.parent.name
    if parent:
        return parent
    return "unknown"


def load_or_init_manifest(manifest_csv=DEFAULT_MANIFEST_CSV):
    manifest_csv = Path(manifest_csv)
    manifest = {}
    if manifest_csv.exists():
        with open(manifest_csv, "r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                manifest[row["file_uuid"]] = row
        print(f"[manifest] 读取已存在的 manifest，共 {len(manifest)} 条记录")
    else:
        print(f"[manifest] 新建 manifest: {manifest_csv}")
    return manifest


def save_manifest_csv(manifest_dict, manifest_csv=DEFAULT_MANIFEST_CSV):
    manifest_csv = Path(manifest_csv)
    with open(manifest_csv, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=MANIFEST_COLUMNS)
        writer.writeheader()
        for k in sorted(manifest_dict.keys()):
            writer.writerow({c: manifest_dict[k].get(c, "") for c in MANIFEST_COLUMNS})


def save_manifest_json(manifest_dict, manifest_json=DEFAULT_MANIFEST_JSON):
    manifest_json = Path(manifest_json)
    with open(manifest_json, "w", encoding="utf-8") as f:
        json.dump(manifest_dict, f, ensure_ascii=False, indent=2)


def collect_raw_files(raw_folder=DEFAULT_RAW_FOLDER):
    raw_folder = Path(raw_folder)
    raws = sorted([p for p in raw_folder.iterdir()
                   if p.is_file() and p.suffix.lower() == ".raw"])
    return raws


def assign_uuids_to_raws(raw_paths, manifest, category_override=None):
    """
    按 raw 的绝对路径判断是否已分配 UUID，未分配则新建。
    返回: dict: raw_path_str -> {"uuid":..., "category":..., ...}
    """
    mapping = {}
    # 先从旧 manifest 反查 raw_absolute_path -> uuid
    raw_to_uuid = {}
    for u, row in manifest.items():
        p = row.get("raw_absolute_path", "")
        if p:
            raw_to_uuid[p] = u

    for raw_path in raw_paths:
        abs_str = str(raw_path.resolve())
        if abs_str in raw_to_uuid:
            u = raw_to_uuid[abs_str]
            cat = manifest[u].get("category_label") or _category_from_path(raw_path, category_override)
            print(f"  [uuid] 复用: {u[:8]}...  <- {raw_path.name}")
        else:
            u = str(uuid.uuid4())
            cat = _category_from_path(raw_path, category_override)
            print(f"  [uuid] 新建: {u[:8]}...  <- {raw_path.name}")
        mapping[abs_str] = {
            "uuid": u,
            "category": cat,
            "raw_path_obj": raw_path,
        }
    return mapping


def step_convert_all_to_mzml(raw_to_uuid_map, mzml_dir=DEFAULT_MZML_DIR,
                             trfp_exe=DEFAULT_TRFP_EXE,
                             skip_existing=True, manifest=None):
    manifest = manifest if manifest is not None else {}
    converted = {}  # uuid -> mzml_path_str
    order = sorted(raw_to_uuid_map.items(), key=lambda x: x[1]["raw_path_obj"].name)

    for raw_abs, info in order:
        u = info["uuid"]
        raw_path = info["raw_path_obj"]
        category = info["category"]
        mzml_name = f"{u}.mzML"
        target_mzml = Path(mzml_dir) / mzml_name

        row = manifest.get(u, {c: "" for c in MANIFEST_COLUMNS})
        row["file_uuid"] = u
        row["raw_original_name"] = raw_path.name
        row["raw_absolute_path"] = str(raw_path.resolve())
        row["category_label"] = category
        row["mzml_file_name"] = mzml_name
        row["mzml_absolute_path"] = str(target_mzml.resolve())
        try:
            row["raw_size_bytes"] = str(raw_path.stat().st_size)
        except Exception:
            row["raw_size_bytes"] = ""

        ok = False
        msg = ""
        try:
            if skip_existing and target_mzml.exists():
                print(f"  [mzml] 已存在，跳过: {mzml_name}")
                ok = True
            else:
                convert_single(raw_path, mzml_dir,
                               trfp_exe=trfp_exe, output_stem=u)
                ok = True
        except Exception as e:
            msg = f"RAW→mzML 失败: {e}"
            print(f"  [mzml] ❌ {raw_path.name}: {msg}")

        converted[u] = str(target_mzml.resolve()) if (ok and target_mzml.exists()) else ""
        row["status"] = "mzml_ok" if ok else "mzml_failed"
        row["error_message"] = msg if not ok else (row.get("error_message") or "")
        row["processed_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        manifest[u] = row

    return converted


def step_build_parquet(mzml_dir=DEFAULT_MZML_DIR,
                       pqt_dir=DEFAULT_PQT_DIR,
                       raw_to_uuid_map=None,
                       manifest=None,
                       output_file_name="lcms_peak_dataset.parquet",
                       peak_window_size=57,
                       mz_intensity_ratio=0.02):
    manifest = manifest if manifest is not None else {}
    mzml_dir = Path(mzml_dir)

    per_file_meta = {}
    for raw_abs, info in (raw_to_uuid_map or {}).items():
        u = info["uuid"]
        mzml_name = f"{u}.mzML"
        per_file_meta[mzml_name] = {
            "file_uuid": u,
            "raw_original_name": info["raw_path_obj"].name,
            "category_label": info["category"],
        }

    pqt_path = pqt_process_folder(
        str(mzml_dir),
        output_dir=str(pqt_dir),
        output_file_name=output_file_name,
        peak_window_size=peak_window_size,
        mz_intensity_ratio=mz_intensity_ratio,
        per_file_meta=per_file_meta,
    )

    try:
        import pandas as pd
        if pqt_path and os.path.exists(pqt_path):
            df = pd.read_parquet(pqt_path)
            g = df.groupby("file_uuid")
            for u, sub in g:
                if u in manifest:
                    manifest[u]["parquet_ok"] = "1"
                    manifest[u]["parquet_num_peaks"] = str(len(sub))
                    if manifest[u]["status"] in ("", "mzml_ok"):
                        manifest[u]["status"] = "pqt_ok"
            # 失败的文件
            for u in manifest:
                if u not in g.groups:
                    if manifest[u].get("parquet_ok") == "1":
                        pass
                    else:
                        # 仅当 mzml 存在时才标记 pqt_failed
                        mzml_p = Path(manifest[u].get("mzml_absolute_path", ""))
                        if mzml_p.exists() and (manifest[u].get("parquet_ok") or "") == "":
                            manifest[u]["parquet_ok"] = "0"
                            manifest[u]["status"] = "pqt_failed"
    except Exception as e:
        print(f"[step_build_parquet] 统计 parquet 每个 uuid 的峰数时出错: {e}")

    return pqt_path


def step_build_npy(mzml_dir=DEFAULT_MZML_DIR,
                   npy_dir=DEFAULT_NPY_DIR,
                   bin_width=0.05,
                   auto_infer_range=True,
                   mz_min=None, mz_max=None,
                   apply_relative_per_scan=False):
    result = npy_process_folder(
        str(mzml_dir),
        output_dir=str(npy_dir),
        mz_min=mz_min, mz_max=mz_max,
        bin_width=bin_width,
        auto_infer_range=auto_infer_range,
        apply_relative_per_scan=apply_relative_per_scan,
    )
    return result


def merge_npy_row_ranges_into_manifest(npy_result, manifest):
    if npy_result is None:
        return
    meta_path = npy_result.get("meta_json")
    if not meta_path or not os.path.exists(meta_path):
        return
    with open(meta_path, "r", encoding="utf-8") as f:
        meta = json.load(f)

    ranges = meta.get("per_file_row_ranges", {}) or {}
    # key 是 源 mzml 文件名（不含目录），如 "xxx.mzML"；我们这里 xxx 就是 uuid
    for mzml_name, info in ranges.items():
        stem = Path(mzml_name).stem
        if stem in manifest:
            s = int(info.get("row_start", 0))
            e = int(info.get("row_end", 0))
            manifest[stem]["npy_ok"] = "1"
            manifest[stem]["npy_row_start"] = str(s)
            manifest[stem]["npy_row_end"] = str(e)
            manifest[stem]["npy_num_scans"] = str(e - s)
            st = manifest[stem].get("status", "")
            if st in ("pqt_ok", "mzml_ok"):
                manifest[stem]["status"] = "all_ok"


def run_pipeline(raw_folder=DEFAULT_RAW_FOLDER,
                 output_root=DEFAULT_OUTPUT_ROOT,
                 trfp_exe=DEFAULT_TRFP_EXE,
                 skip_existing_mzml=True,
                 category_override=None,
                 # PQT
                 peak_window_size=57,
                 mz_intensity_ratio=0.02,
                 # NPY
                 bin_width=0.05,
                 auto_infer_mz=True,
                 mz_min=None, mz_max=None,
                 apply_relative_per_scan=False):
    _ensure_dirs()
    mzml_dir = Path(output_root) / "mzML"
    pqt_dir = Path(output_root) / "PQT"
    npy_dir = Path(output_root) / "NPY"
    manifest_csv = Path(output_root) / "manifest.csv"

    manifest = load_or_init_manifest(manifest_csv)

    print("\n" + "=" * 60)
    print("[Step 0] 收集 RAW 文件 & 分配 UUID")
    print("=" * 60)
    raw_paths = collect_raw_files(raw_folder)
    print(f"  共 {len(raw_paths)} 个 .raw 在 {raw_folder}")
    raw_to_uuid_map = assign_uuids_to_raws(raw_paths, manifest, category_override=category_override)
    save_manifest_csv(manifest, manifest_csv)

    print("\n" + "=" * 60)
    print("[Step 1] RAW → mzML (ThermoRawFileParser)")
    print("=" * 60)
    step_convert_all_to_mzml(raw_to_uuid_map, mzml_dir=mzml_dir,
                             trfp_exe=trfp_exe, skip_existing=skip_existing_mzml,
                             manifest=manifest)
    save_manifest_csv(manifest, manifest_csv)

    print("\n" + "=" * 60)
    print("[Step 2] mzML → Parquet (peak-level dataset)")
    print("=" * 60)
    step_build_parquet(
        mzml_dir=mzml_dir, pqt_dir=pqt_dir,
        raw_to_uuid_map=raw_to_uuid_map, manifest=manifest,
        peak_window_size=peak_window_size,
        mz_intensity_ratio=mz_intensity_ratio,
    )
    save_manifest_csv(manifest, manifest_csv)

    print("\n" + "=" * 60)
    print("[Step 3] mzML → NPY (binned feature matrix)")
    print("=" * 60)
    npy_result = step_build_npy(
        mzml_dir=mzml_dir, npy_dir=npy_dir,
        bin_width=bin_width,
        auto_infer_range=auto_infer_mz,
        mz_min=mz_min, mz_max=mz_max,
        apply_relative_per_scan=apply_relative_per_scan,
    )
    merge_npy_row_ranges_into_manifest(npy_result, manifest)
    save_manifest_csv(manifest, manifest_csv)

    print("\n" + "=" * 60)
    print("[Done] 最终 manifest 状态统计")
    print("=" * 60)
    status_count = {}
    for u, row in manifest.items():
        s = row.get("status", "") or "<empty>"
        status_count[s] = status_count.get(s, 0) + 1
    for k, v in sorted(status_count.items()):
        print(f"  {k}: {v}")

    print(f"\n  manifest CSV : {manifest_csv}")
    print(f"  mzML 目录     : {mzml_dir}")
    print(f"  PQT 目录      : {pqt_dir}")
    print(f"  NPY 目录      : {npy_dir}")

    return manifest


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="LC-MS 批处理流水线: RAW → (uuid) → mzML → Parquet + NPY, 生成 manifest.csv"
    )
    parser.add_argument("--raw-folder", default=str(DEFAULT_RAW_FOLDER),
                        help=f"包含 .raw 的目录 (默认 {DEFAULT_RAW_FOLDER})")
    parser.add_argument("--output-root", default=str(DEFAULT_OUTPUT_ROOT),
                        help=f"输出根目录 (默认 {DEFAULT_OUTPUT_ROOT})")
    parser.add_argument("--trfp", default=str(DEFAULT_TRFP_EXE),
                        help=f"ThermoRawFileParser.exe 路径")
    parser.add_argument("--bin-width", type=float, default=0.05,
                        help="NPY 分箱宽度 (Da, 默认 0.05)")
    parser.add_argument("--mz-min", type=float, default=None)
    parser.add_argument("--mz-max", type=float, default=None)
    parser.add_argument("--no-auto-mz", action="store_true",
                        help="关闭自动推断 mz 范围，改用 --mz-min/--mz-max")
    parser.add_argument("--relative-per-scan", action="store_true",
                        help="NPY 每个扫描行除以最大值")
    parser.add_argument("--category", default=None,
                        help="强制所有 RAW 的类别标签，默认使用父目录名（如'患病'）")
    parser.add_argument("--dry-run", action="store_true",
                        help="只执行 Step0+manifest 初始化，不做转换")
    args = parser.parse_args()

    if args.dry_run:
        _ensure_dirs()
        manifest = load_or_init_manifest(Path(args.output_root) / "manifest.csv")
        raw_paths = collect_raw_files(args.raw_folder)
        print(f"dry-run: 共 {len(raw_paths)} 个 RAW")
        raw_to_uuid_map = assign_uuids_to_raws(raw_paths, manifest, args.category)
        save_manifest_csv(manifest, Path(args.output_root) / "manifest.csv")
        print(f"dry-run 完成，manifest CSV: {Path(args.output_root) / 'manifest.csv'}")
    else:
        run_pipeline(
            raw_folder=Path(args.raw_folder),
            output_root=Path(args.output_root),
            trfp_exe=Path(args.trfp),
            skip_existing_mzml=True,
            category_override=args.category,
            peak_window_size=57,
            mz_intensity_ratio=0.02,
            bin_width=args.bin_width,
            auto_infer_mz=not args.no_auto_mz,
            mz_min=args.mz_min, mz_max=args.mz_max,
            apply_relative_per_scan=args.relative_per_scan,
        )
