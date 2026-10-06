import os
import sys
from pathlib import Path
from typing import Optional, Union, List, Dict, Any

import numpy as np
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

try:
    from rdkit import Chem, DataStructs, RDLogger
    from rdkit.Chem import AllChem, MACCSkeys
    from rdkit.Chem.AtomPairs import Pairs as AtomPairs
    from rdkit.Chem.AtomPairs import Torsions

    RDLogger.DisableLog("rdApp.*")
    _RDKIT_AVAILABLE = True
except ImportError as e:  # pragma: no cover
    _RDKIT_AVAILABLE = False
    _IMPORT_ERROR = e

    class _Fallback:
        def __getattr__(self, item):
            raise ImportError(
                "需要先安装 rdkit： pip install rdkit  /  conda install -c conda-forge rdkit\n"
                f"原始错误: {_IMPORT_ERROR}"
            )

    Chem = _Fallback()


SUPPORTED_FP_TYPES = ("morgan", "rdkfp", "maccs", "atom_pairs", "topological_torsion")


def _check_rdkit():
    if not _RDKIT_AVAILABLE:
        raise ImportError(
            "未安装 rdkit。请先安装：\n"
            "  pip install rdkit\n"
            "  或  conda install -c conda-forge rdkit"
        )


def smiles_to_mol(smiles: Optional[str]) -> Any:
    _check_rdkit()
    if smiles is None:
        return None
    s = str(smiles).strip()
    if not s or s.lower() in ("nan", "none", "null"):
        return None
    try:
        mol = Chem.MolFromSmiles(s)
    except Exception:
        return None
    return mol


def _fp_to_numpy(fp) -> np.ndarray:
    arr = np.zeros((1,), dtype=np.float32)
    DataStructs.ConvertToNumpyArray(fp, arr)
    return arr.astype(np.float32)


def smiles_to_fingerprint(
    smiles: Optional[str],
    fp_type: str = "morgan",
    radius: int = 2,
    n_bits: int = 2048,
    use_counts: bool = False,
    return_numpy: bool = True,
) -> Optional[Union[np.ndarray, Any]]:
    """
    将单个 SMILES 转换为分子指纹。

    Parameters
    ----------
    smiles : str or None
    fp_type : str
        支持的类型:
          - "morgan"              Morgan / ECFP (radius, n_bits, use_counts 生效)
          - "rdkfp"               RDKit 拓扑指纹 (n_bits 生效)
          - "maccs"               MACCS-166 公共子结构键（167 bits，忽略 n_bits）
          - "atom_pairs"          Atom Pair 指纹  (n_bits, use_counts 生效)
          - "topological_torsion" Topological Torsion 指纹 (n_bits, use_counts 生效)
    radius : int
        Morgan 指纹的半径（ECFP4 = radius=2，ECFP6 = radius=3）
    n_bits : int
        指纹折叠后的位向量长度（Morgan/RDKFP/AtomPair/Torsion 生效）
    use_counts : bool
        True  返回 Count-based 指纹（ECFC/FCFC 等，值为出现次数）
        False 返回 Binary bit 指纹（0/1）
    return_numpy : bool
        True  -> np.ndarray (dtype=np.float32)
        False -> rdkit ExplicitBitVect / UIntSparseIntVect 原始对象（方便计算 Tanimoto）

    Returns
    -------
    np.ndarray or rdkit.Fingerprint or None（SMILES 解析失败或为空则返回 None）
    """
    fp_type = (fp_type or "morgan").lower().replace("-", "_").replace(" ", "")
    if fp_type not in SUPPORTED_FP_TYPES:
        raise ValueError(
            f"不支持的 fp_type={fp_type!r}，可选: {SUPPORTED_FP_TYPES}"
        )

    mol = smiles_to_mol(smiles)
    if mol is None:
        return None

    fp = None
    _need_bin_from_count = False
    if fp_type == "morgan":
        if use_counts:
            fp = AllChem.GetHashedMorganFingerprint(mol, radius=radius, nBits=n_bits)
        else:
            fp = AllChem.GetMorganFingerprintAsBitVect(mol, radius=radius, nBits=n_bits)
    elif fp_type == "rdkfp":
        fp = Chem.RDKFingerprint(mol, fpSize=n_bits)
    elif fp_type == "maccs":
        fp = MACCSkeys.GenMACCSKeys(mol)
    elif fp_type == "atom_pairs":
        fp = AtomPairs.GetHashedAtomPairFingerprint(mol, nBits=n_bits)
        _need_bin_from_count = not use_counts
    elif fp_type == "topological_torsion":
        fp = Torsions.GetHashedTopologicalTorsionFingerprint(mol, nBits=n_bits)
        _need_bin_from_count = not use_counts

    if fp is None:
        return None

    if not return_numpy and not _need_bin_from_count:
        return fp

    arr = _fp_to_numpy(fp)
    if _need_bin_from_count:
        arr = (arr > 0).astype(np.float32)

    if not return_numpy:
        # caller 要原始对象，但我们用 count 生成再二值化；给回 numpy 即可（Tanimoto 函数也支持 numpy）
        return arr
    return arr


def smiles_list_to_fingerprint_matrix(
    smiles_list: List[Optional[str]],
    fp_type: str = "morgan",
    radius: int = 2,
    n_bits: int = 2048,
    use_counts: bool = False,
    valid_mask: bool = False,
) -> Union[np.ndarray, tuple]:
    """
    批量 SMILES -> (N, D) 指纹矩阵；解析失败的行填 0。

    Returns
    -------
    matrix : np.ndarray, shape=(N, D), dtype=np.float32
    mask   : np.ndarray, shape=(N,) bool, 仅当 valid_mask=True 时一并返回，
             True = 解析成功, False = 解析失败或空 SMILES
    """
    N = len(smiles_list)
    # 用一个保证可解析的小分子探测当前参数下的指纹维度（尤其 MACCS 固定 167bits，不受 n_bits 控制）
    _probe_smiles = "C"
    vec0 = smiles_to_fingerprint(
        _probe_smiles, fp_type=fp_type, radius=radius, n_bits=n_bits, use_counts=use_counts,
        return_numpy=True,
    )
    if vec0 is None:
        raise RuntimeError(f"探测指纹维度失败：probe_smiles={_probe_smiles!r} / fp_type={fp_type!r}")
    D = vec0.shape[0]

    matrix = np.zeros((N, D), dtype=np.float32)
    mask = np.zeros(N, dtype=bool)
    for i, smi in enumerate(smiles_list):
        vec = smiles_to_fingerprint(
            smi, fp_type=fp_type, radius=radius, n_bits=n_bits, use_counts=use_counts,
            return_numpy=True,
        )
        if vec is not None and vec.shape[0] == D:
            matrix[i] = vec
            mask[i] = True
    if valid_mask:
        return matrix, mask
    return matrix


def add_fingerprint_columns_to_dataframe(
    df: pd.DataFrame,
    smiles_col: str = "smiles",
    out_col: str = "morgan_fp",
    fp_type: str = "morgan",
    radius: int = 2,
    n_bits: int = 2048,
    use_counts: bool = False,
    as_bytes: bool = True,
):
    """
    给 pandas DataFrame 追加一列指纹。

    Parameters
    ----------
    as_bytes : bool
        True  -> 以 .tobytes() 的 bytes 形式存一列（适合存 parquet，同 mz_list 风格）
        False -> 直接存 np.ndarray（DataFrame 中为 object 列）

    Returns
    -------
    df : pd.DataFrame（原地修改并返回）
    """
    vecs: List[Optional[np.ndarray]] = []
    for smi in df[smiles_col].tolist():
        vecs.append(smiles_to_fingerprint(
            smi, fp_type=fp_type, radius=radius, n_bits=n_bits, use_counts=use_counts,
            return_numpy=True,
        ))
    if as_bytes:
        df[out_col] = [v.tobytes() if v is not None else b"" for v in vecs]
    else:
        df[out_col] = [v if v is not None else np.array([], dtype=np.float32) for v in vecs]
    df[f"{out_col}_valid"] = [v is not None for v in vecs]
    return df


def decode_fp_bytes(b) -> Optional[np.ndarray]:
    """把 add_fingerprint_columns_to_dataframe(as_bytes=True) 存的 bytes 还原成 float32 数组。"""
    if b is None or (isinstance(b, (bytes, bytearray)) and len(b) == 0):
        return None
    if isinstance(b, (bytes, bytearray)):
        return np.frombuffer(b, dtype=np.float32)
    if isinstance(b, np.ndarray):
        return b.astype(np.float32, copy=False)
    return None


def tanimoto_similarity(fp_a, fp_b) -> Optional[float]:
    """
    两个指纹的 Tanimoto 相似度。
    参数既可以是 rdkit 原始 Fingerprint 对象（return_numpy=False 得到的），
    也可以是 0/1 的 np.ndarray（count 数组也支持：用最小/和近似 Tanimoto）。
    """
    _check_rdkit()
    if fp_a is None or fp_b is None:
        return None
    # 若是 rdkit 的 Vect 对象，直接走 DataStructs
    is_a_vect = not isinstance(fp_a, (np.ndarray, list, tuple))
    is_b_vect = not isinstance(fp_b, (np.ndarray, list, tuple))
    if is_a_vect and is_b_vect:
        try:
            return float(DataStructs.TanimotoSimilarity(fp_a, fp_b))
        except Exception:
            return None
    a = np.asarray(fp_a, dtype=np.float32).reshape(-1)
    bb = np.asarray(fp_b, dtype=np.float32).reshape(-1)
    if a.shape != bb.shape:
        return None
    inter = np.minimum(a, bb).sum()
    union = np.maximum(a, bb).sum()
    if union <= 0:
        return None
    return float(inter / union)


if __name__ == "__main__":
    _check_rdkit()
    demo_smiles = [
        "CCO",                          # 乙醇
        "CC(=O)O",                      # 乙酸
        "c1ccccc1",                     # 苯
        "CN1C=NC2=C1C(=O)N(C(=O)N2C)C",# 咖啡因
        "C(C(=O)O)N",                   # 甘氨酸
        None,
        "",
        "INVALID_SMILES@@@@",
    ]

    for fpt in ("morgan", "rdkfp", "maccs", "atom_pairs", "topological_torsion"):
        mat, ok = smiles_list_to_fingerprint_matrix(
            demo_smiles, fp_type=fpt, n_bits=1024, valid_mask=True,
        )
        print(f"[{fpt:20s}] shape={mat.shape}  ok_count={ok.sum()}/{len(ok)}  dim={mat.shape[1]}")

    print()
    print("=== 单条示例: 乙醇 Morgan(ECFP4, 2048bit) ===")
    v = smiles_to_fingerprint("CCO", fp_type="morgan", radius=2, n_bits=2048)
    print(f"dtype={v.dtype}  shape={v.shape}  sum(bit==1)={int(v.sum())}  nonzero_idx[:10]={v.nonzero()[0][:10]}")

    print()
    print("=== Tanimoto 示例: 苯 vs 乙醇 / 乙酸 vs 乙醇 ===")
    m1 = smiles_to_fingerprint("c1ccccc1", return_numpy=True)
    m2 = smiles_to_fingerprint("CCO", return_numpy=True)
    m3 = smiles_to_fingerprint("CC(=O)O", return_numpy=True)
    print(f"  苯   vs 乙醇: {tanimoto_similarity(m1, m2):.4f}")
    print(f"  乙酸 vs 乙醇: {tanimoto_similarity(m3, m2):.4f}")

    print()
    print("=== DataFrame 集成（模拟 MassBank manifest + 存 parquet 的 bytes 形式）===")
    df_demo = pd.DataFrame({
        "uuid": list(range(len(demo_smiles))),
        "smiles": demo_smiles,
    })
    df_demo = add_fingerprint_columns_to_dataframe(
        df_demo, smiles_col="smiles", out_col="morgan_fp",
        fp_type="morgan", radius=2, n_bits=2048, as_bytes=True,
    )
    print(df_demo[["uuid", "smiles", "morgan_fp_valid"]])
    # 还原回来
    vec_back = decode_fp_bytes(df_demo.loc[0, "morgan_fp"])
    print(f"\n还原第 0 条: dtype={vec_back.dtype}, shape={vec_back.shape}, 1bit 数={int(vec_back.sum())}")
