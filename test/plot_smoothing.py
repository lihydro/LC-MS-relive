import sys
import os
core_math_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'core', 'math')
sys.path.insert(0, core_math_path)
import numpy as np
from Smoothing import moving_average, savitzky_golay, gaussian

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


def simulate():
    np.random.seed(0)
    N = 800
    x = np.linspace(0, 50, N)
    clean = np.zeros(N)
    for c, a, w in [(5, 2.5, 0.8), (13, 3.2, 0.7), (21, 4.0, 0.6),
                     (29, 2.0, 0.9), (37, 3.3, 0.8), (45, 1.8, 1.1)]:
        clean += a * np.exp(-((x - c) ** 2) / (2 * w ** 2))
    clean += 0.05 * np.sin(x / 3)
    noisy = clean + np.random.normal(0, 0.08, N)
    return x, clean, noisy


def main():
    x, clean, noisy = simulate()
    r_ma = np.array(moving_average(noisy.tolist(), 11))
    r_sg = np.array(savitzky_golay(noisy.tolist(), 15, 3))
    r_ga = np.array(gaussian(noisy.tolist(), 15, 3.0))

    fig, axes = plt.subplots(4, 1, figsize=(11, 10), sharex=True)
    axes[0].plot(x, noisy, 'k-', lw=0.6, alpha=0.7, label='Noisy')
    axes[0].plot(x, clean, 'r-', lw=1.2, label='Clean (ground truth)')
    axes[0].legend(), axes[0].set_title('Raw noisy signal vs clean signal')

    axes[1].plot(x, noisy, 'k-', lw=0.4, alpha=0.4)
    axes[1].plot(x, r_ma,  '-', color='#1f77b4', lw=1.1, label='moving_average(w=11)')
    axes[1].plot(x, clean, 'r--', lw=0.8, label='clean')
    axes[1].legend(), axes[1].set_title('moving_average')

    axes[2].plot(x, noisy, 'k-', lw=0.4, alpha=0.4)
    axes[2].plot(x, r_sg,  '-', color='#2ca02c', lw=1.1, label='savgol(w=15,ord=3)')
    axes[2].plot(x, clean, 'r--', lw=0.8, label='clean')
    axes[2].legend(), axes[2].set_title('Savitzky-Golay')

    axes[3].plot(x, noisy, 'k-', lw=0.4, alpha=0.4)
    axes[3].plot(x, r_ga,  '-', color='#ff7f0e', lw=1.1, label='gaussian(w=15,s=3)')
    axes[3].plot(x, clean, 'r--', lw=0.8, label='clean')
    axes[3].legend(), axes[3].set_title('Gaussian')

    axes[-1].set_xlabel('RT (min)')
    plt.tight_layout()
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'smoothing_comparison_simul.png')
    plt.savefig(out, dpi=100)
    print(f'模拟对比图: {out}')

    # real TIC plot
    try:
        import pyopenms as oms
    except ImportError:
        return
    mzml = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'test_file', '18.mzML')
    if not os.path.exists(mzml):
        return
    exp = oms.MSExperiment()
    oms.MzMLFile().load(mzml, exp)
    rt, tic = [], []
    for s in exp:
        if s.getMSLevel() == 1:
            rt.append(s.getRT() / 60.0)
            tic.append(s.get_tic())
    rt = np.array(rt); tic = np.array(tic)
    r_ma2 = np.array(moving_average(tic.tolist(), 11))
    r_sg2 = np.array(savitzky_golay(tic.tolist(), 21, 3))
    r_ga2 = np.array(gaussian(tic.tolist(), 21, 4.5))

    fig, axes = plt.subplots(2, 2, figsize=(14, 7))
    axes = axes.flatten()
    axes[0].plot(rt, tic / tic.max(), 'k-', lw=0.5, label='Raw TIC (norm)')
    axes[0].legend(), axes[0].set_title('Raw TIC (18.mzML, 3594 MS1)')
    axes[1].plot(rt, tic / tic.max(), 'k-', lw=0.3, alpha=0.4)
    axes[1].plot(rt, r_ma2 / r_ma2.max(), '-', color='#1f77b4', lw=1.0, label='MA w=11')
    axes[1].legend(), axes[1].set_title('moving_average')
    axes[2].plot(rt, tic / tic.max(), 'k-', lw=0.3, alpha=0.4)
    axes[2].plot(rt, r_sg2 / r_sg2.max(), '-', color='#2ca02c', lw=1.0, label='SG w=21 o=3')
    axes[2].legend(), axes[2].set_title('Savitzky-Golay')
    axes[3].plot(rt, tic / tic.max(), 'k-', lw=0.3, alpha=0.4)
    axes[3].plot(rt, r_ga2 / r_ga2.max(), '-', color='#ff7f0e', lw=1.0, label='GA w=21 s=4.5')
    axes[3].legend(), axes[3].set_title('Gaussian')
    for ax in axes:
        ax.set_xlabel('RT (min)')
    plt.tight_layout()
    out2 = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'smoothing_comparison_tic.png')
    plt.savefig(out2, dpi=100)
    print(f'真实TIC对比图: {out2}')


if __name__ == '__main__':
    main()
