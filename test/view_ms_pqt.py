import numpy as np
import pandas as pd
import os

base_dir = os.path.abspath(os.path.dirname(__file__))
os.chdir(os.path.join(base_dir, ".."))
#E:\software\Project\LC-MS-relive\dataset\MassBank\PQT\0a0d4dbf-c963-4e9b-8cf8-0988b926a762.parquet
def read_parquet_back(parquet_path):
    df = pd.read_parquet(parquet_path)
    
    def _decode(col):
        if isinstance(col, (bytes, bytearray)):
            return np.frombuffer(col, dtype=np.float32)
        return col
    
    df['mz_list'] = df['mz_list'].apply(_decode)
    df['ms_relative_intensity_list'] = df['ms_relative_intensity_list'].apply(_decode)
    return df
if __name__ == '__main__':
    df = read_parquet_back("dataset/MassBank/PQT/0a0d4dbf-c963-4e9b-8cf8-0988b926a762.parquet")
    '''    
    for i in list(df['mz_list']):
        print(i)
    print(type(list(df['mz_list'])))
    for i in df['ms_relative_intensity_list']:  #两种可遍历对象
        print(i)
    
    #print(df.keys())
    print(df['raw_original_name'][0])       # 此值为物质名
    '''
    print(df['mz_list'])                 # 此值为mz
    #print(df['file_uuid'][0])                   # 此值为uuid
    for i in list(df['mz_list']):
        print(i)

