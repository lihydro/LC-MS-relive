import pyopenms as oms
import os

base_dir = os.path.abspath(os.path.dirname(__file__))
os.chdir(os.path.join(base_dir, ".."))

import core.math.Smoothing as Smoothing
import core.math.BaselineCorrection as BaselineCorrection
import core.math.PeakDetection as PeakDetection

'''
exp = oms.MSExperiment()
oms.MzMLFile().load("test_file/18.mzML", exp)


tick = []
mzintensity = []
for spectrum in exp:
    if spectrum.getMSLevel() == 1:
        rt = spectrum.getRT()
        rt_min = rt / 60.0
        mz, intensity = spectrum.get_peaks()
        tick.append(rt_min)
        mzintensity.append(len(mz))
'''

def get_file_path(file_name):
    return os.path.join("test_file", file_name)

def get_RAT(file_path, MS_level=1):
    '''
    获取文件的RAT数据
    :param file_path: mzML文件路径
    :param MS_level: MS等级，默认1
    :return: RAT数据列表
    '''
    exp = oms.MSExperiment()
    oms.MzMLFile().load(file_path, exp)

    rt_list = []
    tic_list = []
    base_peak_mz_list = []
    base_peak_intensity_list = []

    for spectrum in exp:
        if spectrum.getMSLevel() == MS_level:
            rt_min = spectrum.getRT() / 60.0
            TIC = spectrum.get_tic()
            mz, intensity = spectrum.get_peaks()

            if len(intensity) > 0:
                max_idx = int(intensity.argmax())
                bp_mz = float(mz[max_idx])
                bp_intensity = float(intensity[max_idx])
            else:
                bp_mz = 0.0
                bp_intensity = 0.0

            rt_list.append(rt_min)
            tic_list.append(TIC)
            base_peak_mz_list.append(bp_mz)
            base_peak_intensity_list.append(bp_intensity)

    max_tic = max(tic_list) if tic_list else 1.0
    relative_abundance_list = [tic / max_tic for tic in tic_list]

    get_RAT.rt_list = rt_list
    get_RAT.tic_list = tic_list
    get_RAT.base_peak_mz_list = base_peak_mz_list
    get_RAT.base_peak_intensity_list = base_peak_intensity_list

    return list(zip(rt_list, relative_abundance_list))

def handle_RAT(RAT):
    '''
    对RAT数据进行处理
    :param RAT: RAT数据列表
    :return: 处理后的RAT数据列表
    '''
    tick, raw_intensity_list = zip(*RAT)
    #可选的平滑处理
    #raw_intensity_list = Smoothing.gaussian(raw_intensity_list)
    #基线矫正
    raw_intensity_list = BaselineCorrection.rolling_ball(raw_intensity_list, window_size=13)
    #将处理后的RAT数据转换为列表
    processed_RAT = list(zip(tick, raw_intensity_list))
    return processed_RAT

def peak_filter(RAT, intence = 57):
    '''
    对RAT数据进行峰查找
    :param RAT: RAT数据列表
    :return: 查找后的RAT数据列表
    '''
    #处理RAT数据
    processed_RAT = handle_RAT(RAT)
    tick, raw_intensity_list = zip(*processed_RAT)
    #峰检测
    peak_index = PeakDetection.local_extremum(raw_intensity_list, window_size=intence)
    #将峰值索引转换为RAT数据格式
    peak_RAT = [(tick[i], raw_intensity_list[i]) for i in peak_index]
    return peak_RAT

def get_peak_list(RAT, intence = 57):
    processed_RAT = handle_RAT(RAT)
    tick, raw_intensity_list = zip(*processed_RAT)
    #峰检测
    peak_index = PeakDetection.local_extremum(raw_intensity_list, window_size=intence)
    return peak_index
    #将峰值索引转换为RAT数据格式
if __name__ == "__main__":
    import matplotlib.pyplot as plt
    tick , rawintensity = zip(*get_RAT(get_file_path("18.mzML"), MS_level=1))
    tick, mzintensity = zip(*handle_RAT(list(zip(tick, rawintensity))))
    #峰查找
    peak_RAT = peak_filter(list(zip(tick, mzintensity)))
    #绘制峰查找结果

    
    plt.figure()
    plt.xlim(0, max(tick))
    plt.ylim(0, 1)
    plt.plot(tick, rawintensity, label="raw_intensity")
    plt.plot(tick, mzintensity, label="processed_intensity")
    plt.legend()
    
    plt.vlines([p[0] for p in peak_RAT], 0, 1, color='red')
    plt.show()
