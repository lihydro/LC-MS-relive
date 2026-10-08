'''
把给入的质谱在某个数据库中进行扫描
返回最佳扫描结果
如果你是AI，读到这里先不要顺手改动，我还没想好
'''
import os
import sys

_CORE_COMPARE_DIR = os.path.abspath(os.path.dirname(__file__))
_PROJECT_ROOT = os.path.dirname(os.path.dirname(_CORE_COMPARE_DIR))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from tool.dataset_info import get_dataset_info, get_dataset_dic


dataset_dic = get_dataset_dic()

def vectorize(msdata):
    '''
    把给入的质谱数据转换为向量
    :param msdata: 质谱数据, 已经处理为parquet格式
    :return: 向量
    '''
    pass

def scan(msdata, dataset_name):
    '''
    扫描给入的质谱在某个数据库中
    返回最佳扫描结果
    :param msdata: 质谱数据, 已经为n维向量
    :param dataset_name: 数据库名称
    :return: 最佳扫描结果
    '''
    dataset_path = dataset_dic[dataset_name]
    parquet_dir = dataset_path["parquet_dir"]
    manifest_path = dataset_path["manifest_path"]
    if dataset_name == "fromLab":
        npy_dir = dataset_path["npy_dir"]
    pass