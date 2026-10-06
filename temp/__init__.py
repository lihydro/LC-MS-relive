'''
临时文件目录
存放 core 或 tool 模块的临时文件，如向量文件等。
指定生成的最终数据文件不应该存储在该目录下。
此目录下的文件不应该被手动删除，由程序自动删除。
'''
import os
import stat
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent   # 项目根
TEMP_DIR = Path(__file__).resolve().parent          # = temp/ 目录本身（绝对路径，不依赖 os.chdir）

_KEEP_SUFFIXES = (".py", ".pyc", ".gitkeep", ".gitignore")
_KEEP_BASENAMES = ("__init__.py",)

def get_temp_dir() -> str:
    """返回 temp 目录的绝对路径（推荐其他模块用这个拼路径，而不是手写 'temp/'）。"""
    return str(TEMP_DIR)

def _is_safe_to_delete(filepath: Path) -> bool:
    """三重安全门：存在且是文件 + 仍在 TEMP_DIR 内（防 symlink 逃逸）+ 不在保留白名单。"""
    if not filepath.is_file(follow_symlinks=False):   # follow_symlinks=False：先不追 symlink
        return False
    try:
        real_fp = filepath.resolve(strict=True)
        real_temp = TEMP_DIR.resolve(strict=True)
    except (OSError, FileNotFoundError):
        return False
    # real_fp 的目录前缀必须等于 real_temp（即严格在 temp/ 下，temp/ 自己本身不算）
    try:
        real_fp.relative_to(real_temp)
    except ValueError:
        return False
    if filepath.suffix in _KEEP_SUFFIXES:
        return False
    if filepath.name in _KEEP_BASENAMES:
        return False
    return True

def _force_remove_file(filepath: Path) -> bool:
    """尽力尝试删除单个文件，吞掉所有可预期异常，返回是否删除成功。"""
    try:
        if not _is_safe_to_delete(filepath):
            return False
        # Windows 上可能有只读属性导致 PermissionError
        try:
            if filepath.is_file(follow_symlinks=False):
                os.chmod(filepath, stat.S_IWRITE | stat.S_IREAD | stat.S_IRUSR | stat.S_IWUSR)
        except OSError:
            pass
        # TOCTOU：文件在这一瞬间被别人删了也算成功（忽略 FileNotFoundError）
        try:
            filepath.unlink()
        except FileNotFoundError:
            return True
        return True
    except (PermissionError, IsADirectoryError, OSError) as e:
        print(f"[temp] 删除失败(已跳过): {filepath}  reason={type(e).__name__}: {e}")
        return False

def delete_temp_files(max_delete: int | None = None) -> tuple[int, int]:
    '''
    只允许 core 模块调用，删除 temp/ 目录下所有非保留白名单的临时文件。
    只允许在程序结束时调用。

    Parameters
    ----------
    max_delete : int or None
        最多删除的文件数阈值（防误删），None 表示不限制。

    Returns
    -------
    (deleted_count, failed_count)
    '''
    deleted = 0
    failed = 0

    # 防御：TEMP_DIR 本身必须存在且是目录，且不是项目根/不是系统根
    if not TEMP_DIR.is_dir():
        print(f"[temp] 临时目录不存在，跳过删除: {TEMP_DIR}")
        return 0, 0
    if TEMP_DIR == BASE_DIR or TEMP_DIR.parent == TEMP_DIR:  # parent == self 表示根目录
        print(f"[temp] ⚠️  拒绝执行：TEMP_DIR={TEMP_DIR} 疑似误配置为根/项目根")
        return 0, 0

    it = TEMP_DIR.iterdir()
    for entry in it:
        if max_delete is not None and deleted >= max_delete:
            print(f"[temp] 已达 max_delete={max_delete} 阈值，提前停止")
            break
        # 只处理 temp/ 下第一层文件（子目录按策略：不递归，避免误删嵌套数据；如未来需要递归，显式加 recursive=True 参数 + 更严的白名单）
        if entry.is_dir(follow_symlinks=False):
            continue
        if _force_remove_file(entry):
            deleted += 1
            print(f"已删除: {entry}")
        else:
            # entry 可能是保留白名单文件（正常），也可能是权限失败（已在 _force_remove_file 打印）
            if _is_safe_to_delete(entry):  # 不在白名单里才算真正 failed
                failed += 1

    return deleted, failed