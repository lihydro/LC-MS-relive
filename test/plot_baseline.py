import sys
import os
core_math_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'core', 'math')
sys.path.insert(0, core_math_path)
import numpy as np
from BaselineCorrection import local_min, rolling_ball, median_filtering

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

np.random.seed(42)
N = 500
x = np.linspace(0, 45, N)
true_peaks = np.zeros(N)
for c, a, w in [(6.7, 2.5, 0.8), (13.5, 3.0, 0.7), (20.3, 4.0, 0.6),
                 (27.5, 2.2, 0.9), (35.1, 3.3, 0.8), (41.4, 1.8, 1.0)]:
    true_peaks += a * np.exp(-((x - c)**2 / (2 * w**2)))
true_baseline = 1.2 * np.sin(x / 12) + 0.03 * x + 0.8
signal = true_peaks + true_baseline + np.random.normal(0, 0.05, N)

c1 = np.array(local_min(signal.tolist(), 11))
c2 = np.array(rolling_ball(signal.tolist(), 21))
c3 = np.array(median_filtering(signal.tolist(), 31))

fig, axes = plt.subplots(4, 1, figsize=(11, 10), sharex=True)
axes[0].plot(x, signal, 'k-', lw=0.8, label='Original + baseline')
axes[0].plot(x, true_baseline, 'r--', lw=1.2, label='True baseline')
axes[0].legend()
axes[0].set_title('Original signal & true baseline')
axes[1].plot(x, signal - c1, '-', color='#1f77b4', lw=0.9, label='local_min estimated')
axes[1].plot(x, true_baseline, 'r--', lw=0.8, label='True baseline')
axes[1].legend(), axes[1].set_title('local_min (w=11)')
axes[2].plot(x, signal - c2, '-', color='#2ca02c', lw=0.9, label='rolling_ball estimated')
axes[2].plot(x, true_baseline, 'r--', lw=0.8, label='True baseline')
axes[2].legend(), axes[2].set_title('rolling_ball (w=21)')
axes[3].plot(x, signal - c3, '-', color='#ff7f0e', lw=0.9, label='median_filtering estimated')
axes[3].plot(x, true_baseline, 'r--', lw=0.8, label='True baseline')
axes[3].legend(), axes[3].set_title('median_filtering (w=31)')
axes[-1].set_xlabel('RT (min)')
plt.tight_layout()
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'baseline_comparison.png')
plt.savefig(out, dpi=100)
print(f'图表已保存: {out}')
