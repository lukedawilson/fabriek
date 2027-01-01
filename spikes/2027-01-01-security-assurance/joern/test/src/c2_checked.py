import shutil


def sync_back(export_root, real_repo, rel):
    src = export_root / rel
    dst = real_repo / rel
    if dst.is_symlink():
        raise ValueError("destination symlink")
    shutil.copy2(src, dst, follow_symlinks=False)
