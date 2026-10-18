import threading
from collections import deque
from itertools import islice
from pathlib import Path
from pympler import asizeof
import numpy as np

from tool.view_lc_ms_from_mzml import _load_mzml_for_lc_ms, load_ms1_by_index
from tool.raw_to_mzml import convert_single

from core.compare.datascan import vectorize_user
class DFOO:
    '''
    Dynamic File Operation Object
    '''
    def __init__(self, file_path):
        self.file_path = file_path
        self.type = None                # 文件类型 如raw、mzML、parquet
        self.name = None                # 物质名称
        self.method = None              # 仪器方法 如LC-MS、MS
        self.completed = False          # 文件不完整、不在受支持的类型中、文件损坏或系统无法分析的数据格式
        self.uuid = None                # 文件唯一标识
        self.formula = None             # 物质分子式
        self.mw = None                  # 物质分子量
        self.smiles = None              # 物质SMILES字符串
        self.inchikey = None            # 物质InChIKey
        self.inchi = None               # 物质InChI字符串
        self.ion_mode = None            # 物质离子模式
        self.spectrum_type = None       # 物质谱谱类型
        self.instrument = None          # 仪器类型
        self.collision_energy = None    # 物质碰撞能量
        self.num_peaks_stored = None    # 存储的峰数量

        self.data = {                   # 通用数据结构
            "LC": {
                "tick": np.array([]),
                "intensity": np.array([]),         # 液相色谱数据，若为纯色谱此项为空
                "peak_idx_list": []
            },
            "MS": [     # 可随语境改变结构定义，但不能混用
                # 可为 ms1 spectra 详见tool.view_lc_ms_from_mzml.load_ms1_by_index
            ]   
        }

    def infer_type(self):
        '''
        infer type of file
        '''
        ls = self.file_path.split(".")
        if len(ls) > 1:
            file_type = ls[-1].lower()  # 小写文件类型
            self.type = file_type
            print(f"[DFOO] infer file type as {file_type}")
        else:
            self.type = "unknown"
            print(f"[DFOO/ERROR] fail to infer file type")
        return self.type
    
    def dataget(self, peak_window_size: int = 57, max_peaks=None):
        '''
        get data from file
        '''
        if self.type in ["raw", "mzml", "parquet"]:
            if self.type == "raw":
                return self.get_raw_data(peak_window_size=peak_window_size, max_peaks=max_peaks)
            elif self.type == "mzml":
                return self.get_mzml_data(peak_window_size=peak_window_size, max_peaks=max_peaks)
            elif self.type == "parquet":
                return self.get_parquet_data()
        else:
            self.completed = False
            return None

    def get_raw_data(self, peak_window_size: int = 57, max_peaks=None):
        '''
        get raw data from file
        raw 无法直接解析：先用 ThermoRawFileParser 转成 mzML，再按 mzML 读取（见 get_mzml_data）
        转换结果缓存到 raw 所在扩展名目录同级的 mzml/ 下，避免同一文件反复转换：
          file/upload/<IP>/LC_MS/raw/<uuid>.raw -> file/upload/<IP>/LC_MS/mzml/<uuid>.mzML
        '''
        raw_path = Path(self.file_path)
        base_dir = raw_path.parent.parent if raw_path.parent.name.lower() == "raw" else raw_path.parent
        mzml_dir = base_dir / "mzml"
        mzml_path = mzml_dir / f"{raw_path.stem}.mzML"
        if mzml_path.is_file():
            print(f"[DFOO] raw→mzML 命中转换缓存: {mzml_path}")
        else:
            mzml_dir.mkdir(parents=True, exist_ok=True)
            convert_single(self.file_path, mzml_dir, output_stem=mzml_path.stem)
        return self.get_mzml_data(peak_window_size=peak_window_size, max_peaks=max_peaks,
                                  mzml_path=str(mzml_path))

    def get_mzml_data(self, peak_window_size: int = 57, max_peaks=None, mzml_path: str | None = None):
        '''
        get mzml data from file
        :param mzml_path: mzML 路径；缺省用 self.file_path（raw 转换后由 get_raw_data 传入转换结果）
        '''
        mzml_path = mzml_path or self.file_path
        ctx = _load_mzml_for_lc_ms(mzml_path, peak_window_size=peak_window_size, max_peaks=max_peaks)
        if ctx:
            self.uuid = ctx["uuid"]
            self.data["LC"]["tick"] = ctx["rt_min_arr"]
            self.data["LC"]["intensity"] = ctx["tic_rel_arr"]
            self.data["LC"]["peak_idx_list"] = ctx["peak_idx_list"]
            ms1_spectra = load_ms1_by_index(mzml_path)
            if len(ms1_spectra) != len(self.data["LC"]["tick"]):
                print(f"[DFOO/WARNING] ms1 spectra number not match tick number, try to generate it from spectrum")
                rt_min_gen = np.array([spectrum["rt_min"] for spectrum in ms1_spectra])
                self.data["LC"]["tick"] = rt_min_gen
            self.data["MS"] = ms1_spectra   # 此处保留完整数据结构，后续可按需提取
            self.completed = True
        print(f"[DFOO] get mzml data from file {mzml_path}")
                
                
    def get_parquet_data(self):
        '''
        get parquet data from file
        '''
        pass

    def get_ms1_index_by_rt(self, rt_min) -> int | None:
        '''
        按保留时间对齐到**最近**的数据点，返回其在 LC tick / MS 列表中的下标
        :param rt_min: 目标保留时间
        :return: 最近数据点的下标；无数据时返回 None
        '''
        tick = self.data["LC"]["tick"]
        if tick is None or len(tick) == 0:
            return None
        diffs = np.abs(np.asarray(tick, dtype=np.float64) - float(rt_min))
        return int(np.argmin(diffs))

    def get_ms1_spectra(self, rt_min) -> dict | None:
        '''
        get ms1 spectra from file by rt_min\n
        **shared entry point** for program or user
        自动对齐到最近的数据点
        :param rt_min: rt_min of ms1 spectra
        :return: ms1 spectra by rt_min if found, else None
        '''
        idx = self.get_ms1_index_by_rt(rt_min)
        if idx is None:
            return None
        return self.get_spectrum_by_index(idx)

    def get_spectrum_by_index(self, idx) -> dict | None:
        '''
        按下标取 MS1 谱（下标与 LC tick 顺序一致）
        :param idx: 谱下标
        :return: ms1 spectra if found, else None
        '''
        if idx is None:
            return None
        ms = self.data["MS"]
        if 0 <= int(idx) < len(ms):
            return ms[int(idx)]
        return None

    def get_lc_data(self):
        '''
        取出 LC 画图所用的数据
        :return: (tick, intensity, peak_rt_list, peak_idx_list)
        '''
        tick = np.asarray(self.data["LC"]["tick"], dtype=np.float64)
        intensity = np.asarray(self.data["LC"]["intensity"], dtype=np.float64)
        peak_idx = [int(i) for i in self.data["LC"]["peak_idx_list"] if 0 <= int(i) < len(tick)]
        peak_rt = [float(tick[i]) for i in peak_idx]
        return tick, intensity, peak_rt, peak_idx
class DFML:
    '''
    Dynamic File Management List
    '''
    def __init__(self, max_size: int = 100):
        self.file_list = deque()
        self.max_size = max_size
        self.check_every = 32
        self.check_count = 0
        self._lock = threading.RLock()      # Web 环境下路由可能跑在线程池里，读/改 file_list 需互斥

    def check_size(self, info=True, Q_check=False):
        '''
        check size of file
        :param Q_check: 快速测量。只量最近加入的 10 个文件求平均，再按文件数量外推总大小；
                        适合同类型文件上万级的场景。默认 False 走精确测量（用户小范围上传目录不必开启）
        '''
        with self._lock:
            if Q_check and len(self.file_list) > 10:
                sample = list(islice(self.file_list, 10))   # 只取头部 10 个，避免 list(deque) 的 O(N) 拷贝
                size = int(asizeof.asizeof(sample) / len(sample) * len(self.file_list))
            else:
                size = asizeof.asizeof(list(self.file_list))
        tag = " (Q_check 估算)" if Q_check else ""
        print(f"[DFML] check size of file list, {size/1024:.2f} KB{tag}") if info else None

        return size
    def get(self, uuid) -> "DFOO | None":
        '''
        按 uuid 查找已经读入的文件对象
        :param uuid: 文件唯一标识
        :return: 命中的 DFOO；未命中返回 None
        '''
        if not uuid:
            return None
        with self._lock:
            for f in self.file_list:
                if f.uuid == uuid:
                    return f
        return None
    def add_file(self, file: DFOO, info=True, Q_check=False, check=True):
        '''
        add file to list
        :param Q_check: 透传给 check_size，开启后按"最近 10 个样本"快速估算总大小
        :param check: False 时跳过内存检查与淘汰。整库装载（上万条，明确要全量驻留）时用，省去逐条 asizeof
        '''
        with self._lock:
            self.file_list.appendleft(file)
            if check and len(self.file_list) > 1 :
                if self.check_size(info, Q_check) > self.max_size * 1024 * 1024: # 超过max_sizeMB，弹出第一个文件，默认100MB
                    self.pop_file(info)

        return None
    def pop_file(self, info=True):
        '''
        pop file from list
        '''
        with self._lock:
            if self.file_list:
                del self.file_list[-1]
                print(f"[DFML/POP] has poped file") if info else None
        return None


# 进程级唯一文件管理器（缓存已读入的 DFOO，避免反复切换文件时重复读取）
FILE_MANAGER = DFML(max_size=1024) # 默认缓存 1024MB

print("[DFML] init file manager")

def get_or_load_file(file_path, uuid=None, peak_window_size: int = 57, max_peaks=None, info=True) -> DFOO:
    '''
    先查 DFML 缓存；命中直接返回，未命中才读取新文件并入列
    :param file_path: 文件绝对路径
    :param uuid: 文件唯一标识（缓存键）；为 None 时不做缓存查找
    :param peak_window_size: 峰检测窗口（仅首次读取时生效）
    :param max_peaks: 最多保留的峰数（仅首次读取时生效）
    :return: DFOO 对象
    '''
    cached = FILE_MANAGER.get(uuid)
    if cached is not None:
        print(f"[DFML] cache hit => {uuid}") if info else None  # 可选打印缓存命中信息
        return cached    
    d = DFOO(file_path)
    d.infer_type()
    d.dataget(peak_window_size=peak_window_size, max_peaks=max_peaks)
    if uuid:
        d.uuid = uuid
    FILE_MANAGER.add_file(d, info=True)
    return d


if __name__ == "__main__":
    example = r"e:\software\Project\LC-MS-relive\dataset\fromLab\mzML\00ae7646-d9c4-4f04-8712-3592e5fb2b0c.mzML"
    file0 = DFOO(example)
    file0.infer_type()
    file0.dataget()
    manager = DFML(max_size=1024)
    manager.add_file(file0)
    print(manager.check_size())
    #print(manager.file_list[0].get_ms1_spectra(10)["mz"])
    '''
    example1 = r"e:\software\Project\LC-MS-relive\dataset\fromLab\mzML\0b46a7b9-000f-4d10-a273-2ebdfd041e68.mzML"
    file1 = DFOO(example1)
    file1.infer_type()
    file1.dataget()
    manager.add_file(file1)
    print(manager.file_list[1].get_ms1_spectra(10)["mz"][0])
    print(manager.file_list[0].get_ms1_spectra(10)["mz"][0])
    '''

    test_spectra = manager.file_list[0].get_ms1_spectra(
        manager.file_list[0].get_ms1_index_by_rt(20)
    )
    vector = vectorize_user(test_spectra)
    print(vector.N.tolist())
    
