import shutil


def sync_back(export_root, real_repo, rel):
    src = export_root / rel
    dst = real_repo / rel
    shutil.copy2(src, dst, follow_symlinks=False)


def copy_into_export(repo, export_root, rel):
    src = repo / rel
    dst = export_root / rel
    shutil.copy2(src, dst, follow_symlinks=False)
