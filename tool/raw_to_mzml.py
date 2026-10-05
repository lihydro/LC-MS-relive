import subprocess
from pathlib import Path

DEFAULT_TRFP_EXE = Path(r"E:\software\Project\LC-MS-data\TRFP\ThermoRawFileParser.exe")


def convert_single(raw_path, output_dir, trfp_exe=DEFAULT_TRFP_EXE, output_stem=None):
    raw_path = Path(raw_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    if not raw_path.exists():
        raise FileNotFoundError(f"RAW 文件不存在: {raw_path}")

    trfp_exe = Path(trfp_exe)
    if not trfp_exe.exists():
        raise FileNotFoundError(f"ThermoRawFileParser 不存在: {trfp_exe}")

    if output_stem is None:
        output_stem = raw_path.stem

    expected_mzml = output_dir / f"{output_stem}.mzML"

    cmd = [
        str(trfp_exe),
        "-i", str(raw_path),
        "-b", str(expected_mzml),
        "-f", "1",
    ]

    print(f"[convert_single] RAW → mzML: {raw_path.name}  ->  {expected_mzml.name}")
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print("=== 工具错误输出 ===")
        print(res.stderr)
        print("=== 工具标准输出 ===")
        print(res.stdout)
        raise RuntimeError(f"RAW→mzML 失败: {raw_path.name}")

    if not expected_mzml.exists():
        candidates = list(output_dir.glob("*.mzML"))
        raise FileNotFoundError(
            f"预期的 mzML 未生成，期望: {expected_mzml}，目录下现有: {[c.name for c in candidates]}"
        )

    print(f"  -> 完成: {expected_mzml}")
    return str(expected_mzml)


def convert_folder(raw_folder, output_dir, trfp_exe=DEFAULT_TRFP_EXE,
                   name_mapping=None, skip_existing=True):
    raw_folder = Path(raw_folder)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    raw_files = sorted([p for p in raw_folder.iterdir()
                        if p.is_file() and p.suffix.lower() == ".raw"])

    results = {}
    for raw_path in raw_files:
        if name_mapping is not None:
            stem = name_mapping.get(raw_path.name, raw_path.stem)
        else:
            stem = raw_path.stem

        target = output_dir / f"{stem}.mzML"
        if skip_existing and target.exists():
            print(f"[convert_folder] 已存在，跳过: {target.name}")
            results[raw_path.name] = str(target)
            continue

        try:
            mzml_path = convert_single(raw_path, output_dir,
                                       trfp_exe=trfp_exe, output_stem=stem)
            results[raw_path.name] = mzml_path
        except Exception as e:
            print(f"[convert_folder] ❌ {raw_path.name} 失败: {e}")
            results[raw_path.name] = None

    ok = sum(1 for v in results.values() if v is not None)
    print(f"\n[convert_folder] 完成: {ok}/{len(raw_files)} 成功")
    return results


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="RAW → mzML (ThermoRawFileParser)")
    parser.add_argument("--input", "-i", required=False,
                        help="单个 RAW 文件或包含 RAW 的文件夹")
    parser.add_argument("--output", "-o", required=False,
                        help="mzML 输出目录")
    parser.add_argument("--trfp", default=str(DEFAULT_TRFP_EXE),
                        help=f"ThermoRawFileParser.exe 路径 (默认 {DEFAULT_TRFP_EXE})")
    args = parser.parse_args()

    if args.input is None or args.output is None:
        print("示例用法:")
        print(f"  python {__file__} -i \"E:\\data\\患病\\18.raw\" -o \"dataset\\fromLab\\mzML\"")
        print(f"  python {__file__} -i \"E:\\data\\患病\" -o \"dataset\\fromLab\\mzML\"")
        print(f"\n当前默认 TRFP: {DEFAULT_TRFP_EXE}  存在={DEFAULT_TRFP_EXE.exists()}")
    else:
        p = Path(args.input)
        if p.is_dir():
            convert_folder(p, args.output, trfp_exe=Path(args.trfp), skip_existing=True)
        else:
            convert_single(p, args.output, trfp_exe=Path(args.trfp))
