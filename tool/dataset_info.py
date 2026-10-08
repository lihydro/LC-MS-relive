'''
统一的数据集元数据注册表读取工具。

所有模块（core/compare/datascan.py、tool/view_ms_from_pqt.py 等）
要获取某个数据集的 parquet_dir / manifest_path / npy_dir 等路径，
必须通过本模块读取，而不是内联写 dataset_dic。

新增/删除/修改数据集，只需要编辑：
    dataset/dataset_info.json
'''
import json
import os
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional

_THIS_FILE = Path(__file__).resolve()
_PROJECT_ROOT = _THIS_FILE.parent.parent        # e:\software\Project\LC-MS-relive
_JSON_PATH = _PROJECT_ROOT / "dataset" / "dataset_info.json"

_cached: Optional[Dict[str, Any]] = None


def _load_json() -> Dict[str, Any]:
    global _cached
    if _cached is None:
        if not _JSON_PATH.is_file():
            raise FileNotFoundError(
                f"未找到 dataset_info.json，期望路径: {_JSON_PATH}\n"
                f"请在 dataset/ 目录下创建 dataset_info.json（可参考同目录的示例结构）。"
            )
        with open(_JSON_PATH, "r", encoding="utf-8") as f:
            _cached = json.load(f)
        if not isinstance(_cached, dict) or "datasets" not in _cached:
            raise ValueError(
                f"dataset_info.json 格式错误：根对象必须包含 'datasets' 键。\n文件: {_JSON_PATH}"
            )
    return _cached


def reload() -> Dict[str, Any]:
    """清缓存并重新读取 JSON。调试 / 运行时修改了 json 后调用。"""
    global _cached
    _cached = None
    return _load_json()


def get_raw() -> Dict[str, Any]:
    """返回完整的 json 对象（含 _version / datasets / 其他未来字段），拷贝以避免外部修改缓存。"""
    return deepcopy(_load_json())


def get_dataset_dic() -> Dict[str, Dict[str, str]]:
    """
    返回与原先 dataset_dic 结构完全一致的字典（向后兼容）：
        {
          "MassBank": {"parquet_dir": ..., "manifest_path": ...},
          "fromLab":  {"parquet_dir": ..., "npy_dir": ..., "manifest_path": ...},
        }
    默认路径形式与原代码一致：**相对项目根的相对路径**，并做一次 os.path.normpath 保证与 os.path.join 行为一致。
    """
    ds = _load_json()["datasets"]
    out = deepcopy(ds)
    for _name, info in out.items():
        for k, v in list(info.items()):
            if isinstance(v, str) and k.endswith(("_dir", "_path")):
                info[k] = os.path.normpath(v)
    return out


def _resolve_project_root_if_needed() -> Path:
    """
    有些调用方会在入口处先 os.chdir(项目根)；也有不会的。
    为了兼容：优先用 CWD 能对上 dataset/ 的路径，否则返回固定的 _PROJECT_ROOT。
    """
    cwd = Path.cwd()
    if (cwd / "dataset" / "dataset_info.json").resolve() == _JSON_PATH:
        return cwd
    return _PROJECT_ROOT


def get_dataset_info(
    dataset_name: str,
    resolve_absolute: bool = False,
) -> Dict[str, str]:
    """
    读取单个数据集的信息 dict；不存在则抛 KeyError。

    Parameters
    ----------
    dataset_name : str
        例如 "MassBank" / "fromLab"
    resolve_absolute : bool
        - False（默认，保持与原代码完全一致）：返回相对项目根的相对路径字符串。
          前提：调用方工作目录在项目根（大部分入口都有 os.chdir 保证）。
        - True：返回绝对路径字符串，不依赖 CWD。
    """
    ds = _load_json()["datasets"]
    if dataset_name not in ds:
        avail = ", ".join(sorted(ds.keys()))
        raise KeyError(
            f"未知 dataset_name={dataset_name!r}，可用: {avail}"
        )
    info = deepcopy(ds[dataset_name])
    if resolve_absolute:
        root = _PROJECT_ROOT
        for k, v in list(info.items()):
            if isinstance(v, str) and k.endswith(("_dir", "_path")):
                info[k] = os.path.normpath(str((root / v).resolve()))
    else:
        for k, v in list(info.items()):
            if isinstance(v, str) and k.endswith(("_dir", "_path")):
                info[k] = os.path.normpath(v)
    return info


def list_datasets() -> List[str]:
    return sorted(_load_json()["datasets"].keys())


def ensure_paths(
    dataset_name: str,
    resolve_absolute: bool = False,
    mkdirs: bool = False,
) -> Dict[str, str]:
    """
    与 get_dataset_info 相同，但额外校验路径存在（用于在程序启动早期快速报错）。
    mkdirs=True 时会尝试创建缺失的目录（parquet_dir / npy_dir）。
    """
    info = get_dataset_info(dataset_name, resolve_absolute=resolve_absolute)
    root = _resolve_project_root_if_needed() if not resolve_absolute else None
    for k, v in list(info.items()):
        if not isinstance(v, str):
            continue
        p = Path(v) if resolve_absolute else (root / v)
        if k.endswith("_dir"):
            if not p.exists():
                if mkdirs:
                    p.mkdir(parents=True, exist_ok=True)
                else:
                    raise FileNotFoundError(
                        f"[{dataset_name}] {k}={v} 目录不存在: {p.resolve()}"
                    )
        elif k.endswith("_path"):
            if not p.is_file():
                raise FileNotFoundError(
                    f"[{dataset_name}] {k}={v} 文件不存在: {p.resolve()}"
                )
    return info


if __name__ == "__main__":
    print(f"JSON 路径  : {_JSON_PATH}")
    print(f"项目根推断: {_PROJECT_ROOT}")
    print(f"已注册数据集: {list_datasets()}")
    print()
    for name in list_datasets():
        print(f"=== {name} (relative) ===")
        for k, v in get_dataset_info(name, resolve_absolute=False).items():
            print(f"  {k:20s} = {v}")
        print(f"--- {name} (absolute) ---")
        for k, v in get_dataset_info(name, resolve_absolute=True).items():
            print(f"  {k:20s} = {v}")
        print()
