""" 
分析ESI谱
按照负/正离子模式分类计算
大部分规律与EI谱相同
卤离子会单独出峰
可能出现M+23峰，由于M+Na，其他碱金属同理
负离子模式前端要求单独指定可能存在的M+金属
** 若逻辑正确：输出分子即为最终结果，不存在多解 **
按分子式扫库要求多解

为什么"峰规则"不用改
    氮规则、RDBE、H/C·N/C·O/C 全是「中性分子」口径的规则；ESI 观测到的只是离子峰，
    比中性分子多(或少)了加合物。所以规则本身不动，只把观测 m/z 先还原成中性质量 M，
    再照 EI 那套枚举，全部规则自动成立——需要改的只是"喂哪个质量进去"这一步。
    还原(|q| 为电荷数，q 为带符号电荷，Δ 为离子相对中性分子新增的原子)：
        m/z * |q| = M + mass(Δ) - q * m_e     =>     M = m/z * |q| - mass(Δ) + q * m_e
    单电荷例：[M-H]- 为 M - 1.007276(质子质量，不是氢原子 1.007825)，[M+Cl]- 为 M + 34.969402
    与 EI 的另一处差别：同位素比要按「离子组成」(中性 + Δ)算，[M+Cl]- 会多出 37Cl 的 M+2 档
本阶段只跑负离子模式（正离子加合物表已备好，逻辑同）。
"""
from core.compare.atomic_mass import MONOISOTOPIC_MASS
from core.compare.molecule import MSdata, DictMolecule, TargetMZ, TOL

_ELECTRON = 0.00054858      # 电子质量 / Da；离子与中性分子的换算要带这一项

# 实测同位素比的整体尺度因子（仅用于 ESI）。
# 依据：MassBank 负离子 LC-ESI-QTOF 实测 M+1/M 系统性低于理论(基峰饱和/检测器非线性)，
# 统计 149 条真值谱的 (M+1 实测/理论)，中位数 0.846、p10 0.729、p90 1.084，
# 取中位数的倒数 ≈1.18 作为默认补偿系数。适用范围仅限类 QTOF 的 ESI 全扫描数据；
# 若换用未偏低的仪器(如多数 EI/低分辨)，应显式传 iso_scale=1.0 关闭。
DEFAULT_ISO_SCALE = 1.18

# 加合物表：名称 -> (Δ组成, 离子电荷 q)
# Δ 为离子相对中性分子新增的原子，负计数表示丢失；q 为带符号电荷（负离子模式为 -1）
ADDUCTS = {
    # 负离子模式
    "[M-H]-":      ({"H": -1}, -1),
    "[M+Cl]-":     ({"Cl": 1}, -1),
    "[M+HCOO]-":   ({"C": 1, "H": 1, "O": 2}, -1),
    "[M+CH3COO]-": ({"C": 2, "H": 3, "O": 2}, -1),
    # 正离子模式
    "[M+H]+":      ({"H": 1}, 1),
    "[M+Na]+":     ({"Na": 1}, 1),
    "[M+NH4]+":    ({"N": 1, "H": 4}, 1),
    "[M+K]+":      ({"K": 1}, 1),
}

MODE_ADDUCTS = {
    "negative": ["[M-H]-", "[M+Cl]-", "[M+HCOO]-", "[M+CH3COO]-"],
    "positive": ["[M+H]+", "[M+Na]+", "[M+NH4]+", "[M+K]+"],
}


def _delta_mass(delta: dict) -> float:
    '''Δ组成的质量 / Da（由 MONOISOTOPIC_MASS 现算，与原子质量同源）'''
    return sum(MONOISOTOPIC_MASS[e] * n for e, n in delta.items())


def neutral_mass(mz: float, adduct: str) -> float:
    '''
    观测离子 m/z 还原为中性分子质量 M
    :param adduct: ADDUCTS 的键，如 "[M-H]-"
    '''
    delta, q = ADDUCTS[adduct]
    return abs(q) * mz - _delta_mass(delta) + q * _ELECTRON


def ion_formula(formula: dict, adduct: str) -> dict:
    '''
    中性分子式 -> 对应离子的同位素组成(中性 + Δ)，供算理论同位素包络
    :return: 离子组成；Δ 中要丢掉的原子中性里不够时该加合物不成立，返回 None
    '''
    delta, _ = ADDUCTS[adduct]
    ion = dict(formula)
    for e, n in delta.items():
        left = ion.get(e, 0) + n
        if left < 0:
            return None
        if left:
            ion[e] = left
        else:
            ion.pop(e, None)
    return ion


class MSdataESI(MSdata):
    """ 一张 ESI 谱：先把观测峰还原成中性质量，再按 EI 的规则枚举与打分 """

    def __init__(self, mz: list, intensity: list, mode: str = "negative"):
        super().__init__(mz, intensity)
        if mode not in MODE_ADDUCTS:
            raise ValueError("mode 仅支持 %s" % list(MODE_ADDUCTS))
        self.mode = mode
        self.adducts = list(MODE_ADDUCTS[mode])

    def analyze(self, adducts: list = None, threshold: float = 1.0, tol: float = 0.02,
                max_k: int = 2, mass_tol: float = TOL, strict: bool = False,
                ppm_weight: float = 1.0, iso_weight: float = 50.0,
                iso_scale: float = DEFAULT_ISO_SCALE,
                max_mz: float = 600.0) -> list:
        '''
        逐簇 × 逐加合物：还原中性质量 -> 枚举分子式 -> 按「质量误差 + 同位素丰度比」打分
        与 EI 的 analyze_spectrum 只有两点不同：观测峰先减加合物还原成中性 M；同位素比按离子组成算
        另有两点 EI 不需要的取舍：①只处理带 M+1(13C 卫星)证据的簇——真加合物离子必有 M+1，
        而 LC-MS 单张 MS1 里大量噪声簇没有同位素峰，isotope_deviation 对"未检出"返回 0(视为完美)，
        若不滤掉它们会以满分的 iso 项霸占榜首、把鉴别力全废掉；②极性与加合物由 mode 决定
        :param adducts: 要尝试的加合物，缺省用当前模式的全部
        :param threshold: 参与分析的相对强度阈值(占基峰百分比，内部先归一到 0~100)
        :param tol: 同位素归组的间距容差 / Da
        :param max_k: 最多归到 M+max_k
        :param mass_tol: 中性质量误差窗口 / Da，传给 TargetMZ.generate_fit_molecule
        :param strict: 传给 TargetMZ.generate_fit_molecule 的严格模式
        :param ppm_weight / iso_weight: 两项得分的权重
        :param iso_scale: 实测同位素比的整体尺度因子，比较前乘到实测比值上，补偿 QTOF 类
                          仪器 M+1 系统性偏低；不需要补偿的仪器传 1.0（见 DEFAULT_ISO_SCALE）
        :param max_mz: 观测 m/z 上限，超过的簇跳过枚举(成本随质量爆炸，与 EI 同)
        :return: 按 score 升序的候选，每项含 mz/adduct/neutral/formula/fixed/ppm/iso_dev/ratios/score
        '''
        adducts = self.adducts if adducts is None else adducts
        spectrum = MSdata(self.mz, self.relative_intensity())      # 归一后的同一张谱，threshold 即占基峰百分比
        results = []
        for c in spectrum.group_envelope(tol=tol, max_k=max_k, threshold=threshold):
            if c["mz"] > max_mz:                    # 成本随质量爆炸，高质量簇止血跳过
                continue
            if c["ratios"][0] <= 0:                 # 无 M+1(13C) 证据，不作为分子离子候选
                continue
            ratios = c["ratios"] if iso_scale == 1.0 else [r * iso_scale for r in c["ratios"]]
            for ad in adducts:
                m_neutral = neutral_mass(c["mz"], ad)
                if m_neutral <= 0:
                    continue
                for mol in TargetMZ(m_neutral).generate_fit_molecule(strict=strict, tol=mass_tol):
                    ion = ion_formula(mol.formula, ad)
                    if ion is None:                 # 中性里没有可丢的原子，该加合物不成立
                        continue
                    ppm = (mol.mass - m_neutral) / m_neutral * 1e6
                    dev = DictMolecule(ion).isotope_deviation(ratios, max_k)
                    results.append({"mz": c["mz"], "adduct": ad, "neutral": round(m_neutral, 6),
                                    "formula": mol.spell(), "fixed": mol.formula,
                                    "ppm": round(ppm, 2), "iso_dev": round(dev, 4),
                                    "ratios": [round(r, 4) for r in c["ratios"]],
                                    "score": round(abs(ppm) * ppm_weight + dev * iso_weight, 4)})
        results.sort(key=lambda d: d["score"])
        return results


if __name__ == "__main__":
    from tool.dataget_kit import get_ms_data_from_mzml
    ms = get_ms_data_from_mzml()
    mz = ms["mz"].tolist()
    intensity = ms["intensity"].tolist()            # LC-MS 是绝对强度，analyze 内部会归一到 0~100
    spec = MSdataESI(mz, intensity, mode="negative")
    results = spec.analyze(threshold=1.0, max_mz=600.0)
    print("peaks=%d  candidates=%d" % (len(mz), len(results)))
    for r in results[:10]:
        print("  m/z %9.4f  %-11s  %-16s  ppm=%7.2f  iso=%.4f  score=%.4f"
              % (r["mz"], r["adduct"], r["formula"], r["ppm"], r["iso_dev"], r["score"]))
