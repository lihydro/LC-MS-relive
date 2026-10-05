'''
平滑模块
'''
import numpy as np
from scipy.signal import savgol_filter


def _as_ndarray(data):
    arr = np.asarray(data, dtype=np.float64)
    return arr, arr.shape


def moving_average(data, window_size=3):
    '''
    对一维信号进行移动平均平滑
    :param data: 输入信号（list / np.ndarray）
    :param window_size: 窗口大小（正整数，奇数效果更佳；偶数会自动+1）
    :return: 平滑后的信号 list（与输入等长，边界使用 same 卷积填充）
    '''
    arr, _ = _as_ndarray(data)
    n = len(arr)
    if n == 0:
        return list(data)
    if window_size < 1:
        window_size = 1
    if window_size > n:
        return arr.tolist()
    if window_size % 2 == 0:
        window_size += 1
    if window_size > n:
        return arr.tolist()

    kernel = np.ones(window_size, dtype=np.float64) / window_size
    smoothed = np.convolve(arr, kernel, mode='same')
    return smoothed.tolist()


def savitzky_golay(data, window_size=5, polyorder=2):
    '''
    对一维信号进行 Savitzky-Golay 平滑（多项式最小二乘拟合滤波）
    :param data: 输入信号（list / np.ndarray）
    :param window_size: 窗口长度（正奇数，必须 > polyorder）
    :param polyorder: 拟合多项式阶数（推荐 2~5）
    :return: 平滑后的信号 list（与输入等长，边界使用镜像填充）
    '''
    arr, _ = _as_ndarray(data)
    n = len(arr)
    if n == 0:
        return list(data)
    if window_size < 1:
        window_size = 1
    if window_size > n:
        return arr.tolist()
    if window_size % 2 == 0:
        window_size += 1
    if window_size > n:
        return arr.tolist()
    if polyorder >= window_size:
        polyorder = window_size - 1
    if polyorder < 0:
        polyorder = 0

    smoothed = savgol_filter(arr, window_length=window_size,
                             polyorder=polyorder, mode='mirror')
    return smoothed.tolist()


def gaussian(data, window_size=5, sigma=1.0):
    '''
    对一维信号进行高斯平滑（与归一化高斯核做卷积）
    :param data: 输入信号（list / np.ndarray）
    :param window_size: 卷积核大小（正整数，推荐 3~51；若为偶数自动 +1）
    :param sigma: 高斯标准差（正实数，越大平滑越强，推荐 0.5 ~ window_size/6）
    :return: 平滑后的信号 list（与输入等长，边界 same 填充）
    '''
    arr, _ = _as_ndarray(data)
    n = len(arr)
    if n == 0:
        return list(data)
    if window_size < 1:
        window_size = 1
    if window_size > n:
        return arr.tolist()
    if window_size % 2 == 0:
        window_size += 1
    if window_size > n:
        return arr.tolist()
    if sigma <= 0:
        sigma = max(1.0, window_size / 6.0)

    half = window_size // 2
    x = np.arange(-half, half + 1, dtype=np.float64)
    kernel = np.exp(-(x ** 2) / (2.0 * sigma ** 2))
    kernel_sum = kernel.sum()
    if kernel_sum > 0:
        kernel /= kernel_sum

    smoothed = np.convolve(arr, kernel, mode='same')
    return smoothed.tolist()
