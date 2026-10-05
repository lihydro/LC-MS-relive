import sys
import os
import numpy as np

core_math_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'core', 'math')
sys.path.insert(0, core_math_path)

from BaselineCorrection import local_min, rolling_ball, median_filtering


def test_simulated():
    print('=== 1. 模拟数据验证 ===')
    np.random.seed(42)
    N = 500
    x = np.linspace(0, 1, N)

    true_peaks = np.zeros(N)
    peaks_def = [
        (0.15, 1.8, 0.02), (0.30, 2.5, 0.015), (0.45, 3.0, 0.012),
        (0.60, 1.5, 0.030), (0.78, 2.2, 0.018), (0.92, 1.3, 0.025),
    ]
    for c, a, w in peaks_def:
        true_peaks += a * np.exp(-((x - c) ** 2 / (2 * w ** 2)))

    true_baseline = 0.5 * x ** 2 - 0.3 * x + 0.8 + 0.15 * np.sin(8 * x)
    noise = np.random.normal(0, 0.03, N)
    signal = true_peaks + true_baseline + noise

    ideal_corrected = signal - true_baseline

    algorithms = [
        ('local_min(w=7)',   local_min,         7),
        ('local_min(w=15)',  local_min,        15),
        ('rolling_ball(w=11)', rolling_ball,   11),
        ('rolling_ball(w=31)', rolling_ball,   31),
        ('median_filtering(w=11)', median_filtering, 11),
        ('median_filtering(w=31)', median_filtering, 31),
    ]

    header = f"  {'算法':<30s} {'基线RMSE':>10s} {'校正RMSE':>10s} {'非零比例':>8s} {'信号>0最小值':>10s}"
    print(header)
    print('  ' + '-' * (len(header) - 2))

    for name, func, ws in algorithms:
        corrected = np.array(func(signal.tolist(), ws))
        assert len(corrected) == N, f'{name}: 长度不匹配 {len(corrected)} vs {N}'
        est_baseline = signal - corrected
        rmse_b = float(np.sqrt(np.mean((est_baseline - true_baseline) ** 2)))
        rmse_c = float(np.sqrt(np.mean((corrected - ideal_corrected) ** 2)))
        nonzero = (corrected > 0).sum() / N * 100
        min_pos = corrected[corrected > 0].min() if (corrected > 0).any() else 0.0
        print(f'  {name:<30s} {rmse_b:10.6f} {rmse_c:10.6f} {nonzero:7.1f}% {min_pos:10.6f}')


def test_boundary():
    print('\n=== 2. 边界条件测试 ===')
    cases = [
        ('空列表', []),
        ('单元素', [5.0]),
        ('全零', [0.0] * 5),
        ('常数', [2.5] * 20),
        ('单调递增', [float(i) for i in range(1, 11)]),
        ('纯峰脉冲', [0.0, 0.0, 5.0, 0.0, 0.0, 10.0, 0.0, 0.0]),
    ]
    for label, data in cases:
        for func_name, func in [('local_min', local_min),
                                ('rolling_ball', rolling_ball),
                                ('median_filtering', median_filtering)]:
            r = func(data, 3)
            assert isinstance(r, list), f'{label}/{func_name} 返回不是 list'
            assert len(r) == len(data), (f'{label}/{func_name} 长度变化 '
                                         f'{len(data)}->{len(r)}')
            assert all(v >= 0 for v in r), f'{label}/{func_name} 出现负值'
        print(f'  {label:12s}: len={len(data):3d}  -> OK')


def test_actual_tic():
    print('\n=== 3. 实际 mzML TIC 验证 ===')
    try:
        import pyopenms as oms
    except ImportError:
        print('  pyopenms 未安装，跳过实际数据测试')
        return

    mzml_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             '..', 'test_file', '18.mzML')
    if not os.path.exists(mzml_path):
        print(f'  文件不存在: {mzml_path}，跳过')
        return

    exp = oms.MSExperiment()
    oms.MzMLFile().load(mzml_path, exp)

    rt, tic = [], []
    for s in exp:
        if s.getMSLevel() == 1:
            rt.append(s.getRT() / 60.0)
            tic.append(s.get_tic())

    print(f'  MS1 扫描数: {len(tic)}，RT范围 [{rt[0]:.2f}, {rt[-1]:.2f}] min')
    print(f'  原始TIC范围: [{min(tic):.4e}, {max(tic):.4e}]')

    algorithms = [
        ('local_min(w=5)',      local_min,           5),
        ('rolling_ball(w=31)',  rolling_ball,       31),
        ('median_filter(w=51)', median_filtering,   51),
    ]
    for name, func, ws in algorithms:
        corrected = np.array(func(tic, ws))
        removed = np.array(tic) - corrected
        removed_pct = removed.sum() / (np.sum(np.abs(tic))) * 100
        print(f'  {name:<25s}: 校正后范围=[{corrected.min():.4e}, '
              f'{corrected.max():.4e}], 去除基线强度占比={removed_pct:.2f}%')
        assert corrected.min() >= 0
        assert len(corrected) == len(tic)
    print('  实际数据: PASS')


if __name__ == '__main__':
    test_simulated()
    test_boundary()
    test_actual_tic()
    print('\n✅ 所有校验通过')
