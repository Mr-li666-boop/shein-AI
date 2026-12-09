from pathlib import Path


def resolve_material_path(input_path: Path, relative_path: str) -> Path:
    parts = relative_path.split("/")

    # 协议要求使用正斜杠分隔的相对路径，禁止盘符和目录跳转。
    if "\\" in relative_path or ":" in relative_path:
        raise ValueError(f"非法材料路径：{relative_path}")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"非法材料路径：{relative_path}")

    root = input_path.resolve().parent
    path = root

    # 逐级检查目录和文件，拒绝符号链接。
    for part in parts:
        path = path / part
        if path.is_symlink():
            raise ValueError(f"材料路径包含符号链接：{relative_path}")

    path = path.resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"材料路径超出了输入目录：{relative_path}")
    if not path.is_file():
        raise FileNotFoundError(path)

    return path