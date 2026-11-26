"""
分子类
构造质谱分析时的常用函数

高分辨 EI 质谱的精确匹配与分子式推断（万分之一量级，m/z 带小数）；
原 exact_calculate.py 的分散功能已按职责归入本模块的类：
    DictMolecule       单个分子式：质量、拼写、合法性规则、同位素包络与偏差
    PredictedMolecule  预测出来的某个质荷比下可能的分子式
    TargetMZ           目标质荷比：枚举该质量下所有可能的分子式
    MSdata             一张谱：同位素归组、逐簇枚举打分、分子离子候选与判定

适用范围
    仅处理 m/z 带小数的高分辨 EI 谱（TOF / FT 等）：分子式质量匹配窗取 TOL(1 mDa)，
    同位素归组容差取 2 mDa 起、可按仪器分辨率适当放宽。
    仅整数 m/z 的整数质量谱缺小数质量与同位素分辨，候选集爆炸（实测中位约 1000 条、
    最大 23.7 万条），无法推断；是否整数谱由调用方先行判断并跳过，本模块不予处理。

实测基线（MassBank 真·高分辨 EI 非整数谱 223 条：M 峰存在 95 / 缺失 128，归组 tol=2 mDa）
    最高质量置信簇单同位素峰命中真值 M：M 存在 83.2%，总体 35.4%（上限 96.8%）
    全量 793 条 EI-HR 记录中 88% 源数据本身无分子离子峰（糖/多羟基化合物脱水），
    这是总体命中率偏低的主因，也决定了分子离子判定只宜做「检测 + 判定」而非强行猜测
    MSdata.molecular_ion_verdict 判定 113 条，判定者精度 57.5%（M 存在子集约 92.9%），
    代价是覆盖降到约 74%；不可判定者中约 15 条若强取 Top-1 本可正确
"""
import bisect
import math

from core.compare.atomic_mass import MONOISOTOPIC_MASS, ATOMIC_MASS, ISOTOPE_ABUNDANCE

SPELL_ORDER = ["C", "H", "O", "N", "P", "S", "Cl", "Br", "I", "Si"]   # 自然拼写顺序
ELEMENTS = ["I", "Br", "Cl", "S", "P", "Si", "F", "C", "N", "O"]   # 穷举顺序：重元素优先缩小质量窗；C 先于 N/O 以便按经验比例剪枝

# 对地球上的元素而言，用round是不会出问题的
LOSS = {e: {a: round(m - a, 12) for a, m in iso.items()} for e, iso in ATOMIC_MASS.items()}
'''
质量亏损: 元素 -> {质量数: 精确质量 - 质量数 / Da}，重同位素为负值
'''

TOL = 0.001  # 允许误差 / Da
'''
EI 的分子离子是 M+•，比中性分子质量低约 0.000549 Da(一个电子)，
叠加仪器误差后实测偏差约 0.15~0.7 mDa，故不能用更紧的窗。
'''

bounds = {          # 人为上限：元素个数上限，同时作为枚举剪枝与 passes_rules 判定的同口径上界
    'N': 5,         # 在 Kind & Fiehn「Seven Golden Rules」经验上限上再削减，抑制高杂原子式候选
    'O': 10,        # 依据 MassBank 负离子 ESI 标定（60 条）：候选池 511->199(2.6x)、耗时 121s->28s，
    'S': 2,         #      top5 50.0%->53.4%、top10 58.6%->63.8%；代价是真值被上限排除 15->18/60
    'P': 2,
    'Cl': 2,
    'Br': 2,
    'I': 1,
    'Si': 2,
    'F': 5,
}

# 分子合法性规则中使用的经验比例，用于枚举时提前收紧元素个数上界(不改变结果集)
_H_RATIO_LO, _H_RATIO_HI = 0.2, 3.1          # H/C
_RATIO_HI = {"N": 1.3, "O": 1.2}             # N/C、O/C
_INF = float("inf")

M1_SPACING = 1.003355   # 13C-12C，单电荷下 M/M+1 的间距
HALO_SPACING = 1.99705  # 重同位素的 +2 台阶：37Cl / 34S / 81Br 彼此相差 < 0.002，可合并

FRAG_TOL = 0.005                     # 碎片丢失匹配容差 / Da
MAX_FRAG_PEAKS = 60                  # 参与推断的最多碎片数(按强度取前 N)，抑制噪声与组合爆炸

# 常见中性丢失（EI 碎片 = M - 丢失），质量由 MONOISOTOPIC_MASS 现算，保证与原子质量同源
_LOSS_COMP = [
    {"H": 1}, {"H": 2}, {"C": 1, "H": 3}, {"N": 1, "H": 2}, {"N": 1, "H": 3},
    {"O": 1, "H": 1}, {"H": 2, "O": 1}, {"C": 2, "H": 2}, {"C": 2, "H": 4},
    {"C": 2, "H": 5}, {"C": 3, "H": 7}, {"C": 4, "H": 9}, {"C": 1, "O": 1},
    {"C": 1, "H": 2, "O": 1}, {"C": 1, "H": 3, "O": 1}, {"N": 1, "O": 1},
    {"N": 1, "O": 2}, {"C": 1, "O": 2}, {"C": 2, "H": 3, "O": 1},
    {"C": 2, "H": 5, "O": 1}, {"S": 1}, {"H": 2, "S": 1}, {"S": 1, "O": 2},
    {"H": 1, "Cl": 1}, {"Cl": 1}, {"Br": 1}, {"H": 1, "Br": 1},
    # add more short-chain alkanes
    {"C": 5, "H": 11}, {"C": 6, "H": 13}, {"C": 7, "H": 15}, {"C": 8, "H": 17}, {"C": 9, "H": 19},
    {"C": 3, "H": 6}, {"C": 4, "H": 8},
    {"C": 5, "H": 10}, {"C": 6, "H": 12}, {"C": 7, "H": 14}, {"C": 8, "H": 16}, {"C": 9, "H": 18},
]
NEUTRAL_LOSSES = sorted({round(sum(MONOISOTOPIC_MASS[e] * n for e, n in c.items()), 6)
                         for c in _LOSS_COMP})          # calculate the mass of molecule above


# ── 模块级私有工具：纯质量/列表运算，不含分子语义 ──────────────────────
def _rest_mass_range(elements: list, i: int, c: float) -> tuple:
    '''
    C = c 时，elements[i:] 与叶节点 H 合计可贡献的质量区间 (下界, 上界)
    区间由 passes_rules 的经验规则推出，是任何合法解的必要条件：
        元素个数 <= min(C-比经验值 * c, bounds 中的绝对上限)
    卤素/Si/F 无 C-比约束，但受 bounds 绝对上限限制，故上界仍是有限值(可剪枝)
    '''
    m_h = MONOISOTOPIC_MASS["H"]
    lo = _H_RATIO_LO * m_h * c
    hi = _H_RATIO_HI * m_h * c
    for e in elements[i:]:
        r = _RATIO_HI.get(e)
        cap = bounds.get(e)
        if r is None and cap is None:
            return lo, _INF                        # 既无 C-比也无绝对上限，无法剪枝
        n = cap if r is None else min(r * c, cap if cap is not None else _INF)
        hi += n * MONOISOTOPIC_MASS[e]
    return lo, hi


def _iso_steps(max_k: int, max_halo: int = 12) -> list:
    '''
    同位素台阶候选：a 个 13C(≈+1.003) + b 个重同位素(≈+1.997)
    只认 +1.003 会漏掉卤代物，其丰度最高的峰常是 M+2/M+4... 而被误当作单同位素峰
    :return: possible isotope mass steps
    '''
    return sorted({round(a * M1_SPACING + b * HALO_SPACING, 6)              # The current resolution can't distinguish the isotope of a specific atom.
                   for a in range(0, max_k + 1) for b in range(0, max_halo + 1)} - {0.0})   # filter out 0.0


def _order_steps(max_k: int) -> list:
    '''
    按名义质量偏移 k 分组的同位素台阶候选，即 _iso_steps 中 round(step) == k 者
    同一名义阶可有多个理论位置，如 k=2 既可能是 2 个 13C(+2.007) 也可能是 1 个重同位素(+1.997)，
    二者相差约 9.7 mDa 已超过高分辨 tol，故配 M+k 成员时必须逐个尝试，
    否则 37Cl/34S/81Br 的 M+2 因落在窗外被记成未检出，卤代物/含硫物白丢一档鉴别信息
    :return: 长度 max_k+1 的列表，[k] 为 k 阶的全部候选台阶 / Da
    '''
    out = [[] for _ in range(max_k + 1)]
    for s in _iso_steps(max_k):
        k = round(s)
        if 1 <= k <= max_k:
            out[k].append(s)
    return out


def _convolve(a: list, b: list, max_k: int) -> list:
    '''
    多项式相乘(截断到 max_k 阶)，用于逐元素累加同位素分布
    '''
    out = [0.0] * min(len(a) + len(b) - 1, max_k + 1)       # if property, the min is evaluated at runtime
    for i, x in enumerate(a):                               # i: index of a, x: value of a[i]
        if not x:
            continue
        for j, y in enumerate(b):
            if i + j > max_k:
                break
            out[i + j] += x * y
    return out


def _is_known_loss(x: float, tol: float = FRAG_TOL) -> bool:
    '''x 是否近似等于某个常见中性丢失'''
    if x < -tol:
        return False
    i = bisect.bisect_left(NEUTRAL_LOSSES, x - tol)
    return i < len(NEUTRAL_LOSSES) and NEUTRAL_LOSSES[i] <= x + tol


class DictMolecule:
    """ 一个分子式：质量、拼写、合法性规则、同位素包络与偏差 """

    def __init__(self, formula: dict):
        self.formula = formula
        self.mass = sum(MONOISOTOPIC_MASS[e] * n for e, n in formula.items())

    def spell(self) -> str:
        '''
        分子式拼接
        '''
        formula = ""
        # 自然拼写顺序
        for e in SPELL_ORDER:
            if e in self.formula:
                formula += e + str(self.formula[e]) if self.formula[e] > 1 else e
        # 不在 SPELL_ORDER 中的元素，按元素符号排序后追加
        for e in sorted(set(self.formula) - set(SPELL_ORDER)):
            formula += e + str(self.formula[e]) if self.formula[e] > 1 else e

        return formula

    def mass_criteria(self, mz: float, tol: float = TOL) -> bool:
        '''
        分子质量匹配
        :param tol: 质量误差窗口 / Da，高分辨谱用 TOL(1 mDa)
        '''
        return abs(self.mass - mz) <= tol

    @staticmethod
    def passes_rules(mz: float, fixed: dict, strict: bool = False) -> bool:
        '''
        分子合法性检测, 严格模式不会使用经验数据
        :param mz: 目标中性质量(用于氮规则)
        :param fixed: 分子式字典 {"C": 8, "H": 10, "N": 4, "O": 2}
        之所以用静态方法，是因为枚举过程中 fixed 是边搜边生长的字典，
        若为此每次都实例化 DictMolecule 会多算一次质量
        '''
        # 获取当前fixed各元素数量
        H = fixed.get("H", 0)
        N = fixed.get("N", 0)
        O = fixed.get("O", 0)
        S = fixed.get("S", 0)
        P = fixed.get("P", 0)
        Cl = fixed.get("Cl", 0)
        F = fixed.get("F", 0)
        Br = fixed.get("Br", 0)
        I = fixed.get("I", 0)
        Si = fixed.get("Si", 0)
        C = fixed.get("C", 0)

        # 元素经验比例
        if not strict:
            if C > 0:
                if not (0.2 <= H / C <= 3.1):   return False   # H/C
                if N / C > 1.3:                 return False   # N/C
                if O / C > 1.2:                 return False   # O/C
            else:
                # 无碳时只允许极少数无机/小分子组合
                if sum(fixed.values()) > 12:     return False
        # 元素绝对个数上限(经验值)：与枚举剪枝(_rest_mass_range/max_count)同口径，strict 与否都生效
        for e, cap in bounds.items():
            if fixed.get(e, 0) > cap:
                return False
        # 氮规则
        mass = round(mz)
        if mass % 2 != N % 2:
            return False
        # 不饱和度
        RDBE = C + Si - (H + F + Cl + Br + I) / 2 + (N + P) / 2 + 1
        if RDBE < 0:
            return False
        if strict and RDBE > 20:
            return False
        return True

    def isotope_envelope(self, max_k: int = 3) -> list:        # get theory sequence of the intensity caused by isotope
        '''
        理论同位素包络，按「中子数偏移」分箱(即常规 M+1 / M+2 口径)
        :param max_k: 最高算到 M+max_k
        :return: [M, M+1, ..., M+max_k] 的相对强度，M 归一为 100
        '''
        dist = [1.0]
        for e, n in self.formula.items():                # e: Element, n: Number of atoms
            n = int(n or 0)
            if n <= 0:
                continue
            base = min(ATOMIC_MASS[e])                       # 单同位素 = 最轻同位素   min(dict.values().keys())   Integer
            proto = [0.0] * (max_k + 1)
            for a, p in ISOTOPE_ABUNDANCE.get(e, {}).items():       # a: Mass, p: Abundance.
                # Can't use enumerate(values()) here, because the offset is not continuous,
                # the mass offest is from the number of neutrons, and it may be 2
                # we need to use a - base to get the index of the mass in the proto list
                k = a - base                            # offset of mass
                if 0 <= k <= max_k:
                    proto[k] += p
            if sum(proto) <= 0:                       # some elements have no natural abundance data(like Tc)
                continue
            for _ in range(n):                        # n 个原子的分布 = 单原子分布自卷积 n 次
                dist = _convolve(dist, proto, max_k)
        if dist[0] <= 0:
            return [0.0] * (max_k + 1)
        return [round(v / dist[0] * 100, 4) for v in dist] + [0.0] * (max_k + 1 - len(dist))    # Ensure M peak is 100%, and the length is max_k + 1

    def isotope_deviation(self, ratios: list, max_k: int = 2) -> float:
        '''
        compare actual isotope intensity sequence with the theory one,
        to confirm which element's isotope is the best due to the natural abundance.
        实测与理论同位素强度比的偏差，越小越好
        :param ratios: 实测 [M+1/M, M+2/M, ...]
        :return: 平均相对偏差；实测比值缺失(未检出)的阶不参与计算
        '''
        theo = self.isotope_envelope(max_k)
        dev, n = 0.0, 0
        for k, obs in enumerate(ratios, start=1):
            if obs <= 0:                              # 该阶峰未检出，无法比较，跳过
                continue
            t = theo[k] / 100.0
            dev += abs(obs - t) / (t + 0.05)          # 加 0.05 防止小比值处除零放大
            n += 1
        return dev / max(1, n)


class PredictedMolecule(DictMolecule):
    """ 预测出来的某个质荷比下可能的分子式 """

    def __init__(self, formula: dict, mz: float):
        super().__init__(formula)

        self.mz = mz


class TargetMZ:
    """ 目标质荷比：枚举满足质量误差与合法性规则的全部分子式 """

    def __init__(self, mz: float):
        self.mz = mz

    def max_count(self, element: str, fixed: dict = None, mass_number: int = None, strict: bool = False) -> int:
        '''
        某元素在给定目标质量下可能的最大个数
        :param element: 元素符号，如 "C"
        :param fixed: 已确定的组成 {"H": 12}
        :param mass_number: 指定同位素的质量数；None 时取单同位素质量
        :return: 最大个数, 向下取整
        '''
        if strict and element in bounds:
            # return min(int((self.mz - rest) // m), bounds[element])
            return bounds[element] # 此时大概率会超出范围，不做除法，返回上限

        m = ATOMIC_MASS[element][mass_number] if mass_number is not None else MONOISOTOPIC_MASS[element]
        rest = sum(MONOISOTOPIC_MASS[e] * n for e, n in (fixed or {}).items())
        n = max(0, int((self.mz - rest) // m))

        cap = bounds.get(element)
        if cap is not None:                        # 绝对上限：与 passes_rules 同口径，strict 与否都生效
            n = min(n, cap)

        # 非严格模式下，再用 passes_rules 里的经验比例提前收紧上界(提前剪枝, 不改变结果集)
        # 注意: 只在 C 已确定且 >0 时用 N/C、O/C 上界；无碳情形由 passes_rules 在叶子判定，这里不剪
        if not strict and fixed is not None:
            C = fixed.get("C", 0)
            if C > 0:
                if element == "N":
                    n = min(n, int(1.3 * C) + 1)
                elif element == "O":
                    n = min(n, int(1.2 * C) + 1)
        return n

    def generate_fit_molecule(self, elements: list = None, strict: bool = False, tol: float = TOL) -> list:
        '''
        生成符合目标质荷比的分子式：枚举所有满足质量误差与合法性规则的组合。
        逐层用「剩余质量」收紧当前元素的上界，H 不参与枚举，在叶子处由剩余质量直接解出
        :param elements: 参与枚举的元素及顺序，默认 ELEMENTS
        :param strict: 严格模式，元素上界受 bounds 限制
        :param tol: 质量误差窗口 / Da
        :return: PredictedMolecule 列表
        '''
        elements = ELEMENTS if elements is None else elements
        n_elem = len(elements)
        results, fixed = [], {}
        m_h = MONOISOTOPIC_MASS["H"]

        def dfs(i: int, remaining: float):
            if i >= n_elem:
                return
            e = elements[i]
            m = MONOISOTOPIC_MASS[e]
            lo_n = 0
            hi_n = self.max_count(e, fixed=fixed, strict=strict)
            if not strict:                             # 用经验比例把元素个数收进更小的窗口
                if e == "C":
                    s_lo, s_hi = _rest_mass_range(elements, i + 1, 1.0)
                    if s_hi != _INF:
                        lo_n = max(lo_n, math.floor(remaining / (m + s_hi)))
                        hi_n = min(hi_n, math.ceil(remaining / (m + s_lo)))
                else:
                    c = fixed.get("C", 0)
                    if c > 0:
                        r_lo, r_hi = _rest_mass_range(elements, i + 1, c)
                        if r_hi != _INF:
                            lo_n = max(lo_n, math.floor((remaining - r_hi) / m))
                            hi_n = min(hi_n, math.ceil((remaining - r_lo) / m))
            if lo_n < 0:
                lo_n = 0
            if i == n_elem - 1:
                # 最后一层：直接由剩余质量解出 H 并判定，省掉一层递归
                for n in range(lo_n, hi_n + 1):
                    if n:
                        fixed[e] = n
                    r = remaining - n * m
                    n_h = int(round(r / m_h))
                    if n_h >= 0 and abs(r - n_h * m_h) <= tol:
                        fixed["H"] = n_h
                        if DictMolecule.passes_rules(self.mz, fixed, strict):
                            results.append(PredictedMolecule(dict(fixed), self.mz))
                        del fixed["H"]
                    if n:
                        del fixed[e]
                return
            for n in range(lo_n, hi_n + 1):
                if n:
                    fixed[e] = n
                dfs(i + 1, remaining - n * m)
                if n:
                    del fixed[e]

        dfs(0, self.mz)
        return results


class MSdata:
    """ 一张谱：同位素归组、整体分析、分子离子候选与判定 """

    def __init__(self, mz: list, intensity: list):
        self.mz = mz
        self.intensity = intensity

    def relative_intensity(self) -> list:
        '''把任一口径的强度归一到 0~100(相对基峰)：LC-MS mzML 是绝对强度，MSP 是 0~100，parquet 是 0~1'''
        vals = [float(x) for x in self.intensity]
        m = max(vals) if vals else 0.0
        if m <= 0:
            return [0.0] * len(vals)
        return [x / m * 100.0 for x in vals]

    def _peaks(self, threshold: float = 1.0) -> list:
        '''
        按 m/z 升序的 (m/z, 强度) 峰列表；滤掉 m/z<=0 与低于阈值的峰，最多保留最强的 MAX_FRAG_PEAKS 个
        '''
        peaks = sorted((mz, inten) for mz, inten in zip(self.mz, self.intensity)
                       if mz > 0 and inten >= threshold)        # filter the peaks, at least 1%
        if len(peaks) > MAX_FRAG_PEAKS:                         # 只保留最强的若干碎片，控制噪声与计算量
            peaks = sorted(sorted(peaks, key=lambda p: -p[1])[:MAX_FRAG_PEAKS])
        return peaks

    def group_envelope(self, tol: float = 0.02, max_k: int = 2, threshold: float = 1.0) -> list:
        '''
        同位素包络归组(EI，单电荷)：把 m/z 相差某个同位素台阶(k 个 13C 或含重同位素的 +2 台阶)的峰归到同一单同位素峰下
        :param tol: 与理论间距的容差 / Da，需按分辨率放宽
        :param max_k: 最多归到 M+max_k
        :param threshold: 强度阈值(与 self.intensity 同口径)，低于此值的峰不参与
        :return: [{"mz": 单同位素质量, "intensity": 强度, "ratios": [M+1/M, M+2/M, ...]}, ...]
        '''
        peaks = sorted((mz, inten) for mz, inten in zip(self.mz, self.intensity)
                       if mz > 0 and inten >= threshold)        # filter the peaks, at least 1%. here intensity use value 0~100.
        ms = [p[0] for p in peaks]          # read mz

        # 置信簇筛选：某峰若能由更低的峰 + 某个同位素台阶解释，则它是同位素峰，不作为单同位素候选
        is_isotope = [False] * len(peaks)               # assume that none of the elements are isotope
        steps = _iso_steps(max_k)
        for i in range(len(peaks)):
            if is_isotope[i]:
                continue
            for step in steps:
                lo_v, hi_v = ms[i] + step - tol, ms[i] + step + tol         # confirm upper and lower limits
                if lo_v > ms[-1]:                                           # lower limit is out of range, break
                    break
                j = bisect.bisect_left(ms, lo_v, i + 1)                     # find the index of the first peak that is greater than lo_v, at least i +1
                while j < len(peaks) and ms[j] <= hi_v:                     # go through the known mass, just so a candidate mass falls between the upper and lower limits
                    is_isotope[j] = True                                    # we judge that the candidate mass is an isotope peak
                    j += 1

        clusters = []                                   # 簇，簇头cluster
        order_steps = _order_steps(max_k)               # 名义阶 -> 候选台阶，供配 M+k 成员
        for i, (mz, inten) in enumerate(peaks):
            if is_isotope[i]:                         # 同位素峰，跳过
                continue
            ratios = []
            for k in range(1, max_k + 1):
                targets = [mz + s for s in order_steps[k]]   # 同一名义阶的多个理论位置(如 k=2: 2 个 13C / 1 个重同位素)
                best, best_d = None, tol
                if targets:
                    hi = max(targets) + tol
                    j = bisect.bisect_left(ms, min(targets) - tol, i + 1)
                    while j < len(peaks) and ms[j] <= hi:
                        d = min(abs(ms[j] - t) for t in targets)        # 到任一理论位置最近者
                        if d <= best_d:
                            best, best_d = j, d
                        j += 1
                ratios.append(peaks[best][1] / inten if best is not None else 0.0)      # seek isotope peak, add them to cluster
            clusters.append({"mz": mz, "intensity": inten, "ratios": ratios})
        return clusters

    def fragment_support(self, molecule_mass: float, peaks: list = None, tol: float = FRAG_TOL) -> float:
        '''
        把 molecule_mass 当作分子离子 M+• 时，碎片谱被动解释的程度(强度加权)
        每个碎片 piece_mass 若 molecule_mass - piece_mass 为 0(即 M 峰自身) 或等于常见中性丢失，即认为被解释
        :param peaks: [(piece_mass, intensity), ...] 按 piece_mass 升序；缺省取本谱过滤后的峰
        :return: 被解释峰的强度占比 0~1
        '''
        peaks = self._peaks() if peaks is None else peaks
        num = den = 0.0                                 # sum of intensity of supported peaks, sum of intensity of all peaks
        for piece_mass, intensity in peaks:
            if piece_mass > molecule_mass + tol:         # The pieces won't be bigger than the whole
                continue
            den += intensity
            delta = molecule_mass - piece_mass
            if delta <= tol or _is_known_loss(delta, tol):      # if the signal is itself or a known loss piece
                num += intensity
        return num / den if den else 0.0

    def molecular_ion_candidates(self, threshold: float = 1.0,
                                 tol: float = 0.002, max_k: int = 2, mass_tol: float = TOL,
                                 strict: bool = False, frag_tol: float = FRAG_TOL,
                                 top_n: int = 8, enumerate_formula: bool = True,
                                 min_rel_intensity: float = 0.0) -> list:
        '''
        分子离子推断：以「观测到的置信簇单同位素峰」为主候选，再补「峰 + 常见中性丢失」
        EI 中 M+• 通常是质量最高的真峰(卤代物除外，靠 group_envelope 剔除同位素峰)；
        M 峰未成峰时才退回到「碎片 + 中性丢失」的推断候选
        实测：M 峰缺失(糖/多羟基化合物脱水)时「碎片+中性丢失」上限仅约 35% 且排序无区分力，
        故 source=derived 的候选仅供参照，不应作为可信判定，见 molecular_ion_verdict
        :param tol: 同位素归组容差 / Da，本程序面向高分辨，默认 2 mDa
        :param mass_tol: 候选质量归并窗 / Da
        :param strict: 传给 TargetMZ.generate_fit_molecule 的严格模式
        :param enumerate_formula: 是否对候选质量枚举分子式；False 时只返回排序(适合先验证排序质量)
        :param min_rel_intensity: 观测簇候选的强度下限(相对基峰)，滤掉质量高于 M 的弱杂簇，0 表示不过滤
        :return: 按优先度降序的候选 [{mz, source, support, has_peak, formula, iso_dev, ratios, n_formula}, ...]
        '''
        peaks = self._peaks(threshold)         # This place can be improved, peaks are calculated in group_envelope.
        if not peaks:
            return []
        ms = [p[0] for p in peaks]
        base = max(p[1] for p in peaks)

        clusters = self.group_envelope(tol=tol, max_k=max_k, threshold=threshold)
        # 主候选：观测到的置信簇单同位素峰，按质量降序(M+• 通常是其中质量最高者)
        # 用强度下限滤掉质量高于真值 M 的弱杂簇(实测可使 M 存在时命中率 83.2% -> 84.2%)
        observed = sorted((c["mz"] for c in clusters if c["intensity"] >= min_rel_intensity * base),
                          reverse=True)
        # 碎片一定轻于 M，故 M 不会低于最高置信簇的单同位素峰(卤代物上最高峰常是 M+2n)
        lo = (observed[0] if observed else max(ms)) - mass_tol

        # 备选：峰 + 常见中性丢失，覆盖 M 峰未成峰的情形，按碎片解释度降序
        derived = {round(m + L, 6) for m in ms for L in NEUTRAL_LOSSES}
        derived = sorted((m for m in derived if m >= lo - 1e-9
                          and not any(abs(m - o) <= mass_tol for o in observed)),
                         key=lambda m: (-self.fragment_support(m, peaks, frag_tol), m))

        picked = []                                    # [(质量, 来源)]，观测峰优先，质量相近只保留排前的
        for m, src in [(m, "observed") for m in observed] + [(m, "derived") for m in derived]:
            if any(abs(m - p) <= mass_tol for p, _ in picked):
                continue
            picked.append((m, src))
            if len(picked) >= top_n:
                break

        sup = {m: self.fragment_support(m, peaks, frag_tol) for m, _ in picked}
        has = {m: any(abs(m - x) <= tol for x in ms) for m, _ in picked}
        out = []
        for m, src in picked:
            cl = [c for c in clusters if abs(c["mz"] - m) <= mass_tol]
            ratios = cl[0]["ratios"] if cl else [0.0] * max_k   # 实测同位素比，供 verdict 判断证据强度
            rel_int = round(cl[0]["intensity"] / base, 4) if cl else 0.0
            if not enumerate_formula:                  # 只验证排序：省掉每条谱 top_n 次 DFS 枚举
                out.append({"mz": round(m, 6), "source": src, "support": round(sup[m], 3),
                            "has_peak": has[m], "rel_intensity": rel_int, "formula": None,
                            "iso_dev": None, "ratios": [round(r, 4) for r in ratios],
                            "n_formula": None})
                continue
            fs = TargetMZ(m).generate_fit_molecule(strict=strict, tol=mass_tol)
            best = None
            for mol in fs:
                dev = mol.isotope_deviation(ratios, max_k) if cl else 0.0
                if best is None or dev < best[0]:
                    best = (dev, mol)
            out.append({"mz": round(m, 6), "source": src, "support": round(sup[m], 3),
                        "has_peak": has[m], "rel_intensity": rel_int,
                        "formula": best[1].spell() if best else None,
                        "iso_dev": round(best[0], 4) if best else None,
                        "ratios": [round(r, 4) for r in ratios],
                        "n_formula": len(fs)})
        return out

    def molecular_ion_verdict(self, threshold: float = 1.0,
                              min_rel_intensity: float = 0.05,
                              min_evidence_intensity: float = 0.10, **kw) -> dict:
        '''
        分子离子「检测 + 判定」：在证据充分时才给出可信判定，否则明确判为不可判定
        实测：真·高分辨 EI 谱中 88% 没有分子离子峰(糖/多羟基化合物脱水)，且 M 缺失时
        「碎片 + 中性丢失」候选上限仅约 35% 且排序无区分力，故不应硬猜一个错误答案
        证据判据：最高质量的显著置信簇须同时满足「带 M+1(13C) 成员」与「强度 >= 基峰 10%」
        实测该判据下被判定者的精度由无差别输出的 84.2% 提升到约 92.9%，代价是覆盖降到约 74%
        注意：M 缺失谱中仍有约 34% 的碎片簇满足该形态，无法完全避免误判(见分子离子峰缺失数据)
        :param min_rel_intensity: 观测簇强度下限(相对基峰)，默认 5%，滤掉高于 M 的弱杂簇
        :param min_evidence_intensity: 判定所需的簇强度下限(相对基峰)
        :param kw: 透传给 molecular_ion_candidates 的参数
        :return: {"decidable": bool, "mz": ..., "formula": ..., "reason": ..., "candidates": [...]}
        '''
        cands = self.molecular_ion_candidates(threshold=threshold,
                                              min_rel_intensity=min_rel_intensity, **kw)
        obs = [c for c in cands if c["source"] == "observed"]
        base = {"candidates": cands}
        if not obs:
            return dict(base, decidable=False, mz=None, formula=None,
                        reason="谱中无任何置信同位素簇，无法判定分子离子")
        top = obs[0]
        has_m1 = bool(top["ratios"] and top["ratios"][0] > 0)          # 有 M+1(13C) 成员
        if has_m1 and top["rel_intensity"] >= min_evidence_intensity:
            return dict(base, decidable=True, mz=top["mz"], formula=top["formula"],
                        reason="最高质量置信簇带 M+1(13C) 成员且强度显著，判定为分子离子候选")
        return dict(base, decidable=False, mz=None, formula=None,
                    reason="最高质量置信簇证据不足(缺 M+1 或强度过低)，疑为碎片/噪声或分子离子峰缺失，不予判定")

    def analyze_spectrum(self, threshold: float = 1.0, tol: float = 0.02,
                         max_k: int = 2, strict: bool = False, mass_tol: float = TOL,
                         ppm_weight: float = 1.0, iso_weight: float = 50.0,
                         max_mz: float = 600.0) -> list:
        '''
        EI 谱图整体分析：同位素包络归组 -> 逐簇枚举分子式 -> 按「质量误差 + 同位素丰度比」打分
        强度先归一到 0~100(相对基峰)，故 threshold 是「占基峰的百分比」，
        不再受输入是绝对强度(LC-MS mzML)还是 0~100(MSP)/0~1(parquet) 的口径影响。
        实测(LC-MS 单张 MS1，1390 峰)：逐簇枚举的成本随质量爆炸——单次枚举在
        m/z 100 约 0.001s、300 约 0.2s、600 约 16s；不设闸时 335 个簇 30s 仍跑不完，
        按 1% 截断(56 簇)+ 600Da 上限后降到 5.5s。故 max_mz 之上的簇直接跳过枚举。
        :param threshold: 参与分析的相对强度阈值(占基峰百分比)
        :param tol: 同位素归组的间距容差 / Da
        :param strict: 传给 TargetMZ.generate_fit_molecule 的严格模式
        :param mass_tol: 质量误差窗口 / Da，传给 TargetMZ.generate_fit_molecule
        :param ppm_weight / iso_weight: 两项得分的权重
        :param max_mz: 质量上限 / Da，超过此值的簇不做枚举(成本随质量爆炸)
        :return: 按 score 升序的候选列表，每项含 mz/formula/fixed/ppm/iso_dev/score
        '''
        spectrum = MSdata(self.mz, self.relative_intensity())     # 归一后的同一张谱，threshold 即占基峰百分比
        results = []
        for c in spectrum.group_envelope(tol=tol, max_k=max_k, threshold=threshold):
            if c["mz"] > max_mz:                    # 成本随质量爆炸，高质量簇止血跳过
                continue
            for mol in TargetMZ(c["mz"]).generate_fit_molecule(strict=strict, tol=mass_tol):
                ppm = (mol.mass - c["mz"]) / c["mz"] * 1e6
                dev = mol.isotope_deviation(c["ratios"], max_k)
                results.append({"mz": c["mz"], "formula": mol.spell(), "fixed": mol.formula,
                                "ppm": round(ppm, 2), "iso_dev": round(dev, 4),
                                "ratios": [round(r, 4) for r in c["ratios"]],
                                "score": round(abs(ppm) * ppm_weight + dev * iso_weight, 4)})
        results.sort(key=lambda d: d["score"])
        return results


if __name__ == "__main__":
    test_mz = 299.0523
    print(test_mz)
    print([m.spell() for m in TargetMZ(test_mz).generate_fit_molecule()])

    methane = PredictedMolecule({"C": 1, "H": 4, "Li": 1}, 100.0063)
    print(methane.mass)
    print(methane.spell())
    print(methane.mz)

    from tool.dataget_kit import get_ms_data_from_mzml
    ms_data = get_ms_data_from_mzml()
    mz = ms_data["mz"].tolist()
    intensity = ms_data["intensity"].tolist()   # LC-MS 是绝对强度，analyze_spectrum 内部会归一到 0~100
    msdata = MSdata(mz, intensity)
    results = msdata.analyze_spectrum()         # threshold=1%(占基峰) + max_mz=600 止血
    print("peaks=%d  candidates=%d" % (len(mz), len(results)))
    for r in results[:10]:
        print("  m/z %9.4f  %-16s  ppm=%7.2f  iso=%.4f  score=%.4f"
              % (r["mz"], r["formula"], r["ppm"], r["iso_dev"], r["score"]))
