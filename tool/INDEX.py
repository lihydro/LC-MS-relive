'''
Redirect
'''
from PIL import Image

def read_bmp_pixels_list(filepath):
    img = Image.open(filepath).convert('RGB')
    # getdata() 返回一个可迭代对象，每个元素是 (R, G, B)
    pixel_list = list(img.getdata())
    width, height = img.size
    
    # 按行列访问：pixel_list[y * width + x]
    for y in range(height):
        for x in range(width):
            r, g, b = pixel_list[y * width + x]
    
    return pixel_list, width, height

def show_img_in_shell(pixel_list, width, height):
    for y in range(height):
        for x in range(width):
            r, g, b = pixel_list[y * width + x]
            print(f'\033[48;2;{r};{g};{b}m \033[0m', end='')
        print()


if __name__ == "__main__":
    pixel_list, width, height = read_bmp_pixels_list('tool/e136ce1e90ed12c585c993f8c395fe52.bmp')
    
    show_img_in_shell(pixel_list, width, height)

