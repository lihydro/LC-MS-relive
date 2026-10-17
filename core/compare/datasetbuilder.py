'''
read dataset for comparison
read parquet file then join in DFML
'''
import os
import pandas as pd
import numpy as np

DEFAULT_DATASET_NAME = "MassBank"

from core.DFOO import DFOO, DFML
from tool.dataset_info import get_dataset_dic

dataset_dic = get_dataset_dic()

class DatasetBuilder:
    def __init__(self, dataset_name=DEFAULT_DATASET_NAME):
        self.dataset_name = dataset_name
        self.dataset_info = dataset_dic[dataset_name]
        self.parquet_dir = self.dataset_info["parquet_dir"]
        self.DFML = DFML(max_size=100)      #必要时修改，默认100MB

    def build(self, limit=0):
        '''
        build dataset from parquet file
        :param limit: limit the number of files to build, default is 0 (build all files)
        '''

        def DataFrame_to_DFOO(df: pd.DataFrame, file_path) -> DFOO:
            '''
            仅适用MassBank数据集
            '''
            dfo = DFOO(file_path)
            dfo.type = "parquet"
            dfo.data["MS"] = {
                "mz_list": df['mz_list'][0],
                "intensity_list": df['ms_relative_intensity_list'][0],
            }
            dfo.name = df['raw_original_name'][0]
            dfo.uuid = df['file_uuid'][0]
            dfo.completed = True
            return dfo

        file_list = os.listdir(self.parquet_dir)
        num = limit
        for file in file_list:
            file_path = os.path.join(self.parquet_dir, file)
            df = read_parquet_back(file_path)
            self.DFML.add_file(DataFrame_to_DFOO(df, file_path), info=True)
            num -= 1
            if num == 0:
                break

def read_parquet_back(parquet_path) -> pd.DataFrame:
    df = pd.read_parquet(parquet_path)
    
    def _decode(col):
        if isinstance(col, (bytes, bytearray)):
            return np.frombuffer(col, dtype=np.float32)
        return col
    
    df['mz_list'] = df['mz_list'].apply(_decode)
    df['ms_relative_intensity_list'] = df['ms_relative_intensity_list'].apply(_decode)
    return df



if __name__ == "__main__":
    #print(dataset_dic[DEFAULT_DATASET_NAME])
    MassBank = DatasetBuilder()
    MassBank.build(limit=1)
    print(type(MassBank.DFML.file_list[0].data["MS"]["mz_list"]))
    #print(MassBank.DFML.file_list[0].name)
    #print(MassBank.DFML.file_list[0].uuid)
