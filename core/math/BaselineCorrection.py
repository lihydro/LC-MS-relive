'''
基线校正模块
'''
import numpy as np
from scipy import interpolate
from scipy.ndimage import minimum_filter1d, median_filter


def _as_ndarray(data):
    arr = np.asarray(data, dtype=np.float64)
    original_shape = arr.shape
    return arr, original_shape


def local_min(data, window_size=5):
    '''
    局部最小值基线校正：
        1. 用滑窗取每个位置的局部最小值作为基线锚点
        2. 对锚点做线性插值形成连续基线
        3. 原始信号减去基线得到校正结果（负值截断为0）
    :param data: 一维信号（list / np.ndarray）
    :param window_size: 局部最小窗口（奇数，推荐3~11）
    :return: 校正后的信号（与输入等长的list）
    '''
    arr, _ = _as_ndarray(data)
    n = len(arr)
    if n == 0:
        return list(data)
    if window_size < 1:
        window_size = 1
    half = window_size // 2

    anchors = np.empty(n)
    for i in range(n):
        lo = max(0, i - half)
        hi = min(n, i + half + 1)
        anchors[i] = np.min(arr[lo:hi])

    idx = np.arange(n)
    try:
        f = interpolate.interp1d(idx, anchors, kind='linear',
                                 bounds_error=False,
                                 fill_value=(anchors[0], anchors[-1]))
        baseline = f(idx)
    except Exception:
        baseline = anchors

    corrected = arr - baseline
    corrected[corrected < 0] = 0.0
    return corrected.tolist()


def rolling_ball(data, window_size=21):
    '''
    滚动球（Rolling Ball）基线校正：
        相当于数学形态学开运算：先腐蚀(局部最小)再膨胀(局部最大)，
        估计出"球"在信号下表面滚过的包络线作为基线，原始信号减基线。
    :param data: 一维信号（list / np.ndarray）
    :param window_size: 球半径对应的窗口尺寸（推荐5~51，奇数）
    :return: 校正后的信号（与输入等长的list）
    '''
    arr, _ = _as_ndarray(data)
    n = len(arr)
    if n == 0:
        return list(data)
    if window_size < 1:
        window_size = 1

    eroded = minimum_filter1d(arr, size=window_size, mode='nearest')
    from scipy.ndimage import maximum_filter1d
    baseline = maximum_filter1d(eroded, size=window_size, mode='nearest')

    corrected = arr - baseline
    corrected[corrected < 0] = 0.0
    return corrected.tolist()


def median_filtering(data, window_size=37):
    '''
    中值滤波基线校正：
        用中值滤波估计慢变的基线（中值对尖锐峰不敏感），
        原始信号减去估计基线，得到校正结果（负值截断为0）。
    :param data: 一维信号（list / np.ndarray）
    :param window_size: 中值滤波窗口（奇数，推荐5~51）
    :return: 校正后的信号（与输入等长的list）
    '''
    arr, _ = _as_ndarray(data)
    n = len(arr)
    if n == 0:
        return list(data)
    if window_size < 1:
        window_size = 1
    if window_size % 2 == 0:
        window_size += 1

    baseline = median_filter(arr, size=window_size, mode='nearest')

    corrected = arr - baseline
    corrected[corrected < 0] = 0.0
    return corrected.tolist()
