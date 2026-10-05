import pyopenms as oms
import os
import sys
import matplotlib.pyplot as plt

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from tool.scan_mzML import get_RAT, get_file_path, get_peak_list, handle_RAT


def fetch_peak_MS_data(file_name, peak_indices):
    '''
    按 MS1 级别的全局索引（0..N-1），抓取对应扫描的 RT / mz / intensity
    :param file_name: mzML 文件名（相对 test_file/）
    :param peak_indices: MS1 序号索引列表（由 get_peak_list 返回）
    :return: (tick, mz_list, mzintensity_list)   长度 == len(peak_indices)
    '''
    exp = oms.MSExperiment()
    oms.MzMLFile().load(get_file_path(file_name), exp)
    if peak_indices is None:
        peak_indices = []

    wanted = set(peak_indices)
    tick = []
    mz_list = []
    mzintensity = []

    ms1_index = 0
    for spectrum in exp:
        if spectrum.getMSLevel() == 1:
            if ms1_index in wanted:
                rt_min = spectrum.getRT() / 60.0
                mz, intensity = spectrum.get_peaks()
                tick.append(rt_min)
                mz_list.append(mz)
                mzintensity.append(intensity)
            ms1_index += 1

    print(f'[fetch_peak_MS_data] file={file_name}  共匹配 {len(tick)}/{len(peak_indices)} 个索引')
    return tick, mz_list, mzintensity


def draw_peak_MS_data(tick_list, mz_list, mzintensity,
                      save_dir=None, show_gui=False, max_plots=None):
    '''
    绘制每个峰点的一级质谱图
    :param tick_list: RT 列表（分钟）
    :param mz_list: 每个图的 m/z 数组（list of np.ndarray）
    :param mzintensity: 每个图的 intensity 数组（list of np.ndarray）
    :param save_dir: 若提供（str），把图保存为 PNG；否则只 show
    :param show_gui: True -> 调用 plt.show() 弹窗；在无显示环境下请用 save_dir
    :param max_plots: 最多画前 N 个（默认全部）
    '''
    l = len(tick_list)
    if max_plots is not None:
        l = min(l, max_plots)

    if save_dir:
        os.makedirs(save_dir, exist_ok=True)

    print(f'[draw_peak_MS_data] 准备绘制 {l} 张质谱图'
          + (f' (save -> {save_dir})' if save_dir else ' (GUI show)'))

    for i in range(l):
        fig, ax = plt.subplots(figsize=(9, 4.5))
        ax.plot(mz_list[i], mzintensity[i], '-', lw=0.55)
        ax.set_title(f'MS1 spectrum  @  RT = {tick_list[i]:.4f} min   (peak #{i})')
        ax.set_xlabel('m/z')
        ax.set_ylabel('intensity')
        ax.grid(alpha=0.3)
        fig.tight_layout()

        if save_dir:
            path = os.path.join(save_dir, f'ms_peak_{i:03d}_RT{tick_list[i]:.2f}.png')
            fig.savefig(path, dpi=100)
            if i < 3 or i == l - 1:
                print(f'  saved {path}')

        if show_gui:
            # show 非阻塞模式（避免要关闭每张才画下一张）
            plt.show(block=False)
            plt.pause(0.001)

        # 保存模式下关闭 figure，避免内存积累到 60 张
        if save_dir or not show_gui:
            plt.close(fig)

    if show_gui:
        print('  所有 figure 已弹出，关闭最后一个窗口后程序退出')
        plt.show(block=True)

    print(f'[draw_peak_MS_data] 完成，共 {l} 张')


if __name__ == '__main__':
    FILE = '18.mzML'

    print(f'[main] 读取 {FILE} ...')
    tick, rawintensity = zip(*get_RAT(get_file_path(FILE), MS_level=1))
    print(f'[main] MS1 扫描数: {len(tick)}  RT=[{tick[0]:.3f}, {tick[-1]:.3f}] min')

    print('[main] 基线校正 / 平滑 handle_RAT ...')
    tick_proc, mzintensity_proc = zip(*handle_RAT(list(zip(tick, rawintensity))))

    print('[main] 峰查找 get_peak_list ...')
    peak_list = get_peak_list(list(zip(tick_proc, mzintensity_proc)))
    print(f'[main] 共检出 {len(peak_list)} 个峰索引: '
          f'{list(peak_list)[:10]} ...')

    if len(peak_list) == 0:
        print('[main] ⚠️  没有检出峰，直接退出，请检查 get_peak_list / window_size 参数')
        sys.exit(0)

    tick_ms, mz_ms, i_ms = fetch_peak_MS_data(FILE, peak_list)
    if len(tick_ms) == 0:
        print('[main] ⚠️  fetch_peak_MS_data 没有找到任何匹配的扫描')
        sys.exit(1)

    # 保存 PNG（推荐，尤其是 IDE / 远程环境下“看不到弹窗”时）
    save_folder = os.path.join(BASE_DIR, 'test', 'ms_peak_plots')
    draw_peak_MS_data(tick_ms, mz_ms, i_ms, save_dir=save_folder,
                      show_gui=False)

    # 如果需要弹窗显示（交互式），改成：
    # draw_peak_MS_data(tick_ms, mz_ms, i_ms, save_dir=None, show_gui=True)

    print('[main] 全部完成。打开上方保存目录查看图片。')
