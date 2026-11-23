""" 
To get some data for test.
The return value is static.
"""
from tool.view_lc_ms_from_mzml import load_ms1_by_index

MZML_FILE = "test_file/18.mzML"

def get_ms_data_from_mzml():
    """
    To get ms data from 18.mzML.
    """
    ms_data = load_ms1_by_index(MZML_FILE)
    print("[kit] data get.")
    return ms_data[684]
""" {'rt_min': 8.5140022, 'mz': array([ 100.06981 ,  100.075966,  101.06005 , ..., 1143.0142  ,
       1148.1794  , 1295.3066  ], dtype=float32), 'intensity': array([ 518395.22,  467266.3 , 2116195.  , ...,  473823.16,  513714.56,
        551219.7 ], dtype=float32)} """                     # from 18.mzML index 684

if __name__ == "__main__":
    ms_data = get_ms_data_from_mzml()
    print(ms_data["mz"].tolist())


    