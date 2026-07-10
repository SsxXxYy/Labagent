import os
from langchain.tools import tool

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))

def _safe_path(rel_path: str) -> str:
    """防目录穿越，返回绝对路径。"""
    full = os.path.normpath(os.path.join(PROJECT_ROOT, rel_path))
    if not full.startswith(PROJECT_ROOT):
        raise ValueError(f"不允许操作项目目录外的路径：{rel_path}")
    return full


@tool
def file_op(action: str, path: str, content: str = "", target: str = "") -> str:
    """文件/文件夹操作。action: create_file|create_folder|rename。
    create_file: path=文件路径, content=文件内容（字符串）
    create_folder: path=文件夹路径
    rename: path=原路径, target=新路径"""
    try:
        if action == "create_file":
            full = _safe_path(path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write(content)
            return f"文件已创建：{path}（{len(content)} 字符）"

        elif action == "create_folder":
            full = _safe_path(path)
            os.makedirs(full, exist_ok=True)
            return f"文件夹已创建：{path}"

        elif action == "rename":
            old = _safe_path(path)
            new = _safe_path(target)
            if not os.path.exists(old):
                return f"错误：源路径不存在：{path}"
            os.makedirs(os.path.dirname(new), exist_ok=True)
            os.rename(old, new)
            return f"已重命名：{path} → {target}"

        else:
            return f"错误：不支持的操作「{action}」，可选：create_file / create_folder / rename"
    except ValueError as e:
        return f"路径错误：{e}"
