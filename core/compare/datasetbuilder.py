'''
read dataset for comparison
read parquet file then join in DFML
'''
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix

DEFAULT_DATASET_NAME = "MassBank"

from core.DFOO import DFOO, DFML
from core.compare.datascan import integerize, merge
from tool.dataset_info import get_dataset_dic, get_dataset_info

dataset_dic = get_dataset_dic()

class DatasetBuilder:
    def __init__(self, dataset_name=DEFAULT_DATASET_NAME):
        self.dataset_name = dataset_name
        self.dataset_info = dataset_dic[dataset_name]
        self.parquet_dir = self.dataset_info["parquet_dir"]
        self.DFML = DFML(max_size=100)      #必要时修改，默认100MB

    def build(self, limit=0, info=True, Q_check=False, check=True, workers=8):
        '''
        build dataset from parquet file
        :param limit: 只装载谱库前 limit 个文件，默认 0（全部装载）
        :param info: 是否打印 DFML 内存检查日志；全库扫描（上万条）建议 False
        :param Q_check: 透传给 DFML.add_file；开启后按「最近 10 个样本」快速估算内存占用
        :param check: 透传给 DFML.add_file；False = 跳过逐条内存检查与淘汰（整库全量装载时用）
        :param workers: 并行读取 parquet 的线程数，1 = 串行
        '''

        def DataFrame_to_DFOO(df: pd.DataFrame, file_path) -> DFOO:
            '''
            仅适用MassBank数据集
            '''
            dfo = DFOO(file_path)
            dfo.type = "parquet"
            dfo.data["MS"] = {
                "mz_list": df['mz_list'][0],
                "intensity_list": df['ms_relative_intensity_list'][0],
            }
            dfo.name = df['raw_original_name'][0]
            dfo.uuid = df['file_uuid'][0]
            dfo.completed = True
            return dfo

        file_list = os.listdir(self.parquet_dir)
        if limit and limit > 0:
            file_list = file_list[:limit]
        file_paths = [os.path.join(self.parquet_dir, f) for f in file_list]

        def read_one(file_path) -> DFOO:
            return DataFrame_to_DFOO(read_parquet_back(file_path), file_path)

        if workers and workers > 1 and len(file_paths) > 1:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for dfo in pool.map(read_one, file_paths):
                    self.DFML.add_file(dfo, info=info, Q_check=Q_check, check=check)
        else:
            for file_path in file_paths:
                self.DFML.add_file(read_one(file_path), info=info, Q_check=Q_check, check=check)

def read_parquet_back(parquet_path) -> pd.DataFrame:
    df = pd.read_parquet(parquet_path)
    
    def _decode(col):
        if isinstance(col, (bytes, bytearray)):
            return np.frombuffer(col, dtype=np.float32)
        return col
    
    df['mz_list'] = df['mz_list'].apply(_decode)
    df['ms_relative_intensity_list'] = df['ms_relative_intensity_list'].apply(_decode)
    return df


# ---------------------------------------------------------------------------
# 谱库向量索引（常驻内存）
# ---------------------------------------------------------------------------

def _spectrum_entries(mz, intensity) -> Tuple[np.ndarray, np.ndarray]:
    '''
    单张质谱 → 「整数化 m/z 下标, 强度」的非零项
    与 datascan.vectorize(merge(integerize(mz), intensity)) 等价；
    同一整数 m/z 反复出现时取最后一次的强度，对齐 Vector.setvalue 的覆盖语义。
    '''
    keys, vals = merge(integerize(np.asarray(mz, dtype=np.float64)),
                       np.asarray(intensity, dtype=np.float64))
    keys = np.asarray(keys, dtype=np.int64)
    vals = np.asarray(vals, dtype=np.float64)
    if keys.size > 1:
        _uniq, first_in_reversed = np.unique(keys[::-1], return_index=True)
        last_idx = keys.size - 1 - first_in_reversed       # 原数组中「最后一次出现」的下标
        keys, vals = keys[last_idx], vals[last_idx]
    return keys, vals


class LibraryIndex:
    '''
    谱库向量索引

    一次性把整库读取并转成「稀疏向量矩阵」：行 = 一条谱，列 = 整数化 m/z，值 = 强度。
    之后每次比对只需一次稀疏矩阵乘（毫秒级），无需重复读盘。
    内存约为总峰数量级（MassBank：21010 条 / 约 60 万峰 ≈ 5MB），远小于逐条 DFOO 或稠密矩阵。
    '''

    def __init__(self, dataset_name: str = DEFAULT_DATASET_NAME):
        self.dataset_name = dataset_name
        self.parquet_dir = get_dataset_info(dataset_name, resolve_absolute=True)["parquet_dir"]
        self.names: List[str] = []
        self.uuids: List[str] = []
        self.paths: List[str] = []
        self.matrix: Optional[csr_matrix] = None
        self.norms: np.ndarray = np.zeros(0, dtype=np.float64)
        self.length: int = 0
        self.stamp: Optional[Tuple[int, float]] = None

    def build(self, workers: int = 8) -> "LibraryIndex":
        builder = DatasetBuilder(self.dataset_name)
        # 整库全量装载：跳过逐条 asizeof 内存检查（全库实测约 69MB，远低于 DFML 上限），并并行读盘
        builder.build(limit=0, info=False, check=False, workers=workers)

        rows: List[np.ndarray] = []
        cols: List[np.ndarray] = []
        vals: List[np.ndarray] = []
        length = 1
        for i, dfo in enumerate(builder.DFML.file_list):
            ms = dfo.data["MS"]
            mz = np.asarray(ms["mz_list"], dtype=np.float64)
            intensity = np.asarray(ms["intensity_list"], dtype=np.float64)
            self.names.append(dfo.name or "")
            self.uuids.append(dfo.uuid or "")
            self.paths.append(dfo.file_path)
            if mz.size == 0 or mz.size != intensity.size:
                continue
            keys, group_vals = _spectrum_entries(mz, intensity)
            if keys.size == 0:
                continue
            rows.append(np.full(keys.size, i, dtype=np.int64))
            cols.append(keys)
            vals.append(group_vals)
            length = max(length, int(keys.max()) + 1)

        n = len(self.names)
        self.length = length
        if rows:
            self.matrix = csr_matrix(
                (np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
                shape=(n, length),
            )
        else:
            self.matrix = csr_matrix((n, length))
        squared = np.asarray(self.matrix.multiply(self.matrix).sum(axis=1)).ravel()
        self.norms = np.sqrt(squared)
        self.stamp = _dir_stamp(self.parquet_dir)
        return self

    def query(self, user_vec, top_n: int = 10, limit: int = 0):
        '''
        用户向量 vs 全库 → 余弦相似度前 top_n
        :param user_vec: 用户质谱向量（core.math.Vector.Vector），不足索引长度时补 0
        :param limit: 只在前 limit 条谱里比较，0 = 全部
        :return: ([(行下标, 相似度)] 降序, 实际参与比较的谱条数)
        '''
        n = len(self.names)
        if self.matrix is None or n == 0:
            return [], 0
        u = np.zeros(self.length, dtype=np.float64)          # 补齐到相同长度（补 0）才能做点积
        src = np.asarray(user_vec.N, dtype=np.float64)
        k = min(src.size, self.length)
        u[:k] = src[:k]
        u_norm = float(np.linalg.norm(u))

        rows = n if limit <= 0 else min(n, int(limit))
        scores = np.asarray(self.matrix[:rows] @ u).ravel()
        denom = self.norms[:rows] * u_norm
        sims = np.divide(scores, denom, out=np.zeros_like(scores), where=denom > 0)

        k = min(int(top_n), rows)
        if k <= 0:
            return [], rows
        idx = np.argpartition(-sims, k - 1)[:k]
        idx = idx[np.argsort(-sims[idx], kind="stable")]
        return [(int(i), float(sims[i])) for i in idx], rows

    def spectrum(self, row: int) -> Tuple[np.ndarray, np.ndarray]:
        '''按下标读回该条谱的原始 m/z 与强度（只读 top_n 条，代价可忽略）'''
        df = read_parquet_back(self.paths[row])
        return df['mz_list'][0], df['ms_relative_intensity_list'][0]

    def row_of_uuid(self, uuid: str) -> int:
        '''按谱库 uuid 定位行下标；未命中返回 -1'''
        if not uuid:
            return -1
        try:
            return self.uuids.index(uuid)
        except ValueError:
            return -1

    def row_of_name(self, name: str) -> int:
        '''按谱名定位行下标（重名取第一个）；未命中返回 -1'''
        if not name:
            return -1
        try:
            return self.names.index(name)
        except ValueError:
            return -1


_INDEX_CACHE: Dict[str, LibraryIndex] = {}
_INDEX_LOCK = threading.RLock()


def _dir_stamp(parquet_dir: str) -> Optional[Tuple[int, float]]:
    '''(文件数, 目录 mtime)：谱库增删文件后目录 mtime 会变，据此判断是否需要重建索引'''
    try:
        with os.scandir(parquet_dir) as it:
            count = sum(1 for _ in it)
        return count, os.stat(parquet_dir).st_mtime
    except OSError:
        return None


def get_library_index(dataset_name: str = DEFAULT_DATASET_NAME) -> LibraryIndex:
    '''
    取谱库向量索引（进程内常驻）。谱库无变化时直接命中缓存，不重复读盘。
    '''
    with _INDEX_LOCK:
        index = _INDEX_CACHE.get(dataset_name)
        stamp = _dir_stamp(get_dataset_info(dataset_name, resolve_absolute=True)["parquet_dir"])
        if index is not None and stamp is not None and index.stamp == stamp:
            return index
        index = LibraryIndex(dataset_name).build()
        _INDEX_CACHE[dataset_name] = index
        return index


def invalidate_library_index(dataset_name: str = DEFAULT_DATASET_NAME) -> None:
    '''谱库内容变化后主动作废索引（下次比对时自动重建）'''
    with _INDEX_LOCK:
        _INDEX_CACHE.pop(dataset_name, None)


if __name__ == "__main__":
    #print(dataset_dic[DEFAULT_DATASET_NAME])
    MassBank = DatasetBuilder()
    MassBank.build(limit=1)
    print(MassBank.DFML.file_list[0].data["MS"])
    #print(MassBank.DFML.file_list[0].name)
    #print(MassBank.DFML.file_list[0].uuid)
