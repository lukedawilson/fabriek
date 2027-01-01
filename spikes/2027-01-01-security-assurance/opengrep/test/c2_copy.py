import shutil


def sync_back(export_root, real_repo, rel):
    src = export_root / rel
    dst = real_repo / rel
    # ruleid: fabriek.c2.sync-back-copy-through-destination
    shutil.copy2(src, dst, follow_symlinks=False)


def checked_sync_back(export_root, real_repo, rel):
    src = export_root / rel
    dst = real_repo / rel
    if dst.is_symlink():
        raise ValueError("destination symlink")
    # ok: fabriek.c2.sync-back-copy-through-destination
    shutil.copy2(src, dst, follow_symlinks=False)


def copy_into_export(repo, export_root, rel):
    src = repo / rel
    dst = export_root / rel
    # ok: fabriek.c2.sync-back-copy-through-destination
    shutil.copy2(src, dst, follow_symlinks=False)
