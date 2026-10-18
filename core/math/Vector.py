'''
处理向量计算
'''
import numpy as np
from scipy.spatial.distance import cdist

class Vector:
    def __init__(self, List):
        self.List = List if List else []
        # 强度等数据须按浮点保存，避免用 int 初始化后被 setvalue 截断为 0
        self.N = np.array(self.List, dtype=np.float64) if self.List else np.array([])
    def __len__(self):
        return len(self.N)
    def setvalue(self, index: int, value: float):
        if index >= len(self.N):
            raise ValueError("索引超出范围")
        self.N[index] = value
    def Normalization(self):
        if len(self.N) == 0:
            raise ValueError("向量为空")
        if np.linalg.norm(self.N) == 0:
            raise ValueError("向量长度为 0，无法归一化")
        self.N = self.N / np.linalg.norm(self.N)
    def supplement(self, length: int):
        '''
        向量补充到指定长度(补0)
        :param length: 目标长度
        :return: 补充后的向量
        '''
        if len(self.N) >= length:
            raise ValueError("向量长度超过指定长度")
        self.N = np.pad(self.N, (0, length - len(self.N)), 'constant', constant_values=(0, 0))

def Cosine_similarity(Vector1: Vector, Vector2: Vector):
    if len(Vector1) != len(Vector2):
        raise ValueError("向量维度不匹配")
    return np.dot(Vector1.N, Vector2.N) / (np.linalg.norm(Vector1.N) * np.linalg.norm(Vector2.N))
def Euclidean_distance(Vector1: Vector, Vector2: Vector):
    if len(Vector1) != len(Vector2):
        raise ValueError("向量维度不匹配")
    return np.linalg.norm(Vector1.N - Vector2.N) 

class Matrix:
    def __init__(self, List: list[list[Vector]]):
        self.List = List if List else []
        self.N = np.array([Vector.N for Vector in self.List]) if self.List else np.array([])
    def __len__(self):
        return len(self.N)
    def shape(self):
        return self.N.shape
    def get(self, index: int):
        return self.List[index] if index < len(self.List) else ValueError("索引超出范围")
def similarity_matching(Vector: Vector, Matrix: Matrix):
    if len(Vector) != len(Matrix):
        raise ValueError("向量维度不匹配")
    return cdist(Vector.N, Matrix.N, metric='cosine').argmin(axis=1)




if __name__ == "__main__":
    vec0 = Vector([1, 2, 3])
    vec1 = Vector([4, 5, 6, 0, 5])
    if len(vec0) > len(vec1):
        vec1.supplement(len(vec0))
    if len(vec0) < len(vec1):
        vec0.supplement(len(vec1))

    vec0.Normalization()
    vec1.Normalization()
    print(Cosine_similarity(vec0, vec1))
    
    