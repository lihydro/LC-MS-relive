'''
峰检测
'''

import numpy as np

def local_extremum(data, window_size=37):
    '''
    局部极值检测：
        1. 用滑窗取每个位置的局部最大值
    :param data: 一维信号（list / np.ndarray）
    :param window_size: 局部极值窗口（奇数，推荐3~11）
    :return: 枀值索引列表（与输入等长的list）
    '''
    data = np.asarray(data, dtype=float)
    n = len(data)

    if window_size < 3:
        raise ValueError("window_size 必须 >= 3")
    if window_size % 2 == 0:
        raise ValueError("window_size 必须为奇数")
    if n == 0:
        return []

    half = window_size // 2
    peaks = []

    for i in range(n):
        left = max(0, i - half)
        right = min(n, i + half + 1)
        window = data[left:right]

        if data[i] == window.max() and np.sum(window == data[i]) == 1:
            peaks.append(i)

    return peaks
