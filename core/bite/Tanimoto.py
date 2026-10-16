import struct

WIDTH = 2048
MASK = (1 << WIDTH) - 1

def tanimoto(a, b):
    a &= MASK
    b &= MASK
    inter = (a & b).bit_count()
    union = (a | b).bit_count()
    if union <= 0:
        return None
    return float(inter / union)

def q_rsqrt(number: float) -> float:
    '''
    however it is not quick in python\n
    maybe never use it in production\n
    BUT it should be here\n
    tribute to Quake III
    :param number: float32 number
    :return: float32 number sqrt inverse
    '''
    x2 = number * 0.5
    y = number

    i = struct.unpack('<I', struct.pack('<f', y))[0]    

    i = (0x5f3759df - (i >> 1)) & 0xFFFFFFFF

    y = struct.unpack('<f', struct.pack('<I', i))[0]

    y = y * (1.5 - (x2 * y * y))
    return y

if __name__ == "__main__":
    print(tanimoto(63, 15))
    print(q_rsqrt(2.0))
