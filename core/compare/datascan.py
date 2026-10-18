'''
把给入的质谱在某个数据库中进行扫描
返回最佳扫描结果
'''
from core.math.Vector import Vector, Matrix
import numpy as np
def vectorize(list1: list, list2: list) -> Vector:
    '''
    把给入的质谱数据转换为向量
    :param msdata: 质谱数据
    :return: 向量
    '''
    n = int(max(list1)) + 1     # m/z 本身要作为下标使用，长度需为 max + 1
    vec = Vector([0 for i in range(n)])
    for i in range(len(list1)):
        vec.setvalue(int(list1[i]), float(list2[i]))
    return vec

def integerize(list1: np.ndarray):
    int_list1 = np.round(list1, 0)
    return int_list1
def merge(list1: np.ndarray, list2: np.ndarray):
    '''
    按 list1 的值做「连续分组聚合」：连续相同的值归为一组，
    取该组在 list2 中对应位置的最大值
    :return: (分组后的 list1 值, 每组的 list2 最大值)；两者长度不一致时返回 None
    '''
    lenth = len(list1)
    if lenth != len(list2):
        return None
    if lenth == 0:
        return [], []

    list1 = list1.tolist()
    list2 = list2.tolist()

    final_ls1 = []
    final_ls2 = []

    temp_a = list1[0]           # 当前分组的键
    temp_max = list2[0]         # 当前分组内 list2 的最大值
    for i in range(1, lenth):
        if list1[i] == temp_a:          # 与当前分组同键，只更新最大值
            temp_max = max(temp_max, list2[i])
        else:                           # 键变化，结算当前分组并开启新分组
            final_ls1.append(temp_a)
            final_ls2.append(temp_max)
            temp_a = list1[i]
            temp_max = list2[i]
    final_ls1.append(temp_a)            # 结算最后一组
    final_ls2.append(temp_max)
    return final_ls1, final_ls2

def vectorize_dataset(Data: dict) -> Vector:
    '''
    把已知的质谱数据集转换为向量
    :param Data: 质谱数据集
    :return: 向量
    '''
    mz_list = Data['mz_list']
    intensity_list = Data['intensity_list']

    return vectorize(*merge(integerize(mz_list), intensity_list))


def vectorize_user(ms_spectra: dict) -> Vector:
    '''
    把用户（列选或点选）的质谱数据转换为向量    浮点质荷比
    :param ms_spectra: 用户选择的质谱数据
    :return: 向量
    '''
    mz_list = ms_spectra['mz']
    intensity_list = ms_spectra['intensity']
    return vectorize(*merge(integerize(mz_list), intensity_list))
