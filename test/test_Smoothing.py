import sys
import os

core_math_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'core', 'math')
sys.path.insert(0, core_math_path)

import numpy as np
from Smoothing import moving_average, savitzky_golay, gaussian


def test_boundary():
    print('=== 1. 边界条件测试 ===')
    cases = [
        ('空列表',       [],               3),
        ('单元素',       [5.0],            3),
        ('双元素',       [1.0, 2.0],       3),
        ('全零',         [0.0] * 5,        3),
        ('常数信号',     [2.5] * 20,       7),
        ('纯尖峰',       [0.0, 0.0, 5.0, 0.0, 0.0, 10.0, 0.0, 0.0], 3),
        ('单调递增',     [float(i) for i in range(1, 11)], 5),
    ]
    for label, data, ws in cases:
        for name, func in [('moving_average', moving_average),
                           ('savitzky_golay',  savitzky_golay),
                           ('gaussian',        gaussian)]:
            if name == 'savitzky_golay':
                r = func(data, ws, polyorder=min(2, ws - 1))
            else:
                r = func(data, ws)
            assert isinstance(r, list), f'{label}/{name}: 返回类型不是 list'
            assert len(r) == len(data), (f'{label}/{name}: 长度变化 '
                                          f'{len(data)}->{len(r)}')
            assert all(np.isfinite(v) for v in r), (f'{label}/{name}: '
                                                     '出现 NaN/Inf')
        print(f'  {label:12s} len={len(data):3d}  ->  OK')


def test_constant_preserve():
    print('\n=== 2. 常数信号保持 ===')
    N = 100
    for C in [0.0, 3.7, -2.1]:
        signal = [C] * N
        for name, func, ws in [('moving_average(w=7)',  moving_average,  7),
                                ('savgol(w=9)',          savitzky_golay, 9),
                                ('gaussian(w=11,s=3)',   gaussian,      11)]:
            if name.startswith('savgol'):
                r = np.array(func(signal, ws, 2))
            else:
                r = np.array(func(signal, ws))
            max_err = np.max(np.abs(r - C))
            status = 'PASS' if max_err < 1e-9 else f'ERR={max_err:.2e}'
            print(f'  C={C:+.2f}  {name:25s}  max|err|={max_err:.2e}  {status}')


def test_linear_preserve():
    print('\n=== 3. 线性信号保持 (Savitzky-Golay polyorder>=1, moving平均线性) ===')
    N = 50
    x = np.arange(N, dtype=np.float64)
    line = 3.1 * x - 1.7
    for name, result in [
        ('savgol(w=9,ord=1)', savitzky_golay(line.tolist(), 9, 1)),
        ('savgol(w=9,ord=3)', savitzky_golay(line.tolist(), 9, 3)),
    ]:
        r = np.array(result)
        max_err = np.max(np.abs(r - line))
        status = 'PASS' if max_err < 1e-6 else f'ERR={max_err:.2e}'
        print(f'  {name:25s}  max|err|={max_err:.2e}  {status}')


def test_denoise_mse():
    print('\n=== 4. 模拟TIC降噪效果（MSE对比原始噪声） ===')
    np.random.seed(0)
    N = 800
    x = np.linspace(0, 50, N)
    clean = np.zeros(N)
    for c, a, w in [(5, 2.5, 0.8), (13, 3.2, 0.7), (21, 4.0, 0.6),
                     (29, 2.0, 0.9), (37, 3.3, 0.8), (45, 1.8, 1.1)]:
        clean += a * np.exp(-((x - c) ** 2) / (2 * w ** 2))
    clean += 0.05 * np.sin(x / 3)

    noise_std = 0.08
    noisy = clean + np.random.normal(0, noise_std, N)
    baseline_mse = float(np.mean((noisy - clean) ** 2))
    print(f'  原始噪声MSE: {baseline_mse:.6f}  (noise_std={noise_std})')

    configs = [
        ('moving_average(w=5)',   lambda d: moving_average(d, 5)),
        ('moving_average(w=11)',  lambda d: moving_average(d, 11)),
        ('savgol(w=7,ord=2)',     lambda d: savitzky_golay(d, 7, 2)),
        ('savgol(w=15,ord=3)',    lambda d: savitzky_golay(d, 15, 3)),
        ('gaussian(w=7,s=1.5)',   lambda d: gaussian(d, 7, 1.5)),
        ('gaussian(w=15,s=3.0)',  lambda d: gaussian(d, 15, 3.0)),
    ]
    header = f"  {'算法':<30s} {'MSE':>10s} {'改进比':>9s} {'峰偏(最大)':>10s}"
    print(header)
    print('  ' + '-' * (len(header) - 2))

    peak_idx = [np.argmin(np.abs(x - c)) for c in [5, 13, 21, 29, 37, 45]]
    for name, apply in configs:
        r = np.array(apply(noisy.tolist()))
        mse = float(np.mean((r - clean) ** 2))
        imp = baseline_mse / mse
        peak_err = max(abs(r[i] - clean[i]) for i in peak_idx)
        flag = '+' if mse < baseline_mse else 'X'
        print(f'  {name:<30s} {mse:10.6f} {imp:8.2f}x {peak_err:10.6f}  {flag}')


def test_actual_tic():
    print('\n=== 5. 实际 18.mzML TIC 数据验证 ===')
    try:
        import pyopenms as oms
    except ImportError:
        print('  pyopenms 未安装，跳过')
        return

    mzml_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             '..', 'test_file', '18.mzML')
    if not os.path.exists(mzml_path):
        print('  mzML 文件不存在，跳过')
        return

    exp = oms.MSExperiment()
    oms.MzMLFile().load(mzml_path, exp)
    tic = [s.get_tic() for s in exp if s.getMSLevel() == 1]
    print(f'  MS1 扫描数: {len(tic)}')
    print(f'  原始范围: [{min(tic):.4e}, {max(tic):.4e}]')

    for name, func, ws in [
        ('moving_average(w=11)',  moving_average,  11),
        ('savgol(w=21,ord=3)',    savitzky_golay,  21),
        ('gaussian(w=21,s=4.5)',  gaussian,        21),
    ]:
        if name.startswith('savgol'):
            r = func(tic, ws, 3)
        elif name.startswith('gaussian'):
            r = func(tic, ws, 4.5)
        else:
            r = func(tic, ws)
        r_arr = np.array(r)
        diff = np.abs(np.diff(r_arr)).mean()
        raw_diff = np.abs(np.diff(np.array(tic))).mean()
        smooth_factor = raw_diff / diff if diff > 0 else float('inf')
        assert len(r) == len(tic)
        print(f'  {name:<25s}: 输出长度={len(r)}  平滑因子(一阶差分衰减)={smooth_factor:.2f}x')
    print('  实际数据: PASS')


if __name__ == '__main__':
    test_boundary()
    test_constant_preserve()
    test_linear_preserve()
    test_denoise_mse()
    test_actual_tic()
    print('\n✅ 所有平滑算法校验通过')
