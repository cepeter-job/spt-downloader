"""Pin the local destination before asking for Merge Sedotan overwrite consent."""

from hashlib import file_digest
import stat


def existing_output_state(output):
    try:
        info = output.lstat()
        if (not stat.S_ISREG(info.st_mode) or output.is_symlink()
                or getattr(info, 'st_file_attributes', 0) & 0x400):
            return None
        with output.open('rb') as stream:
            digest = file_digest(stream, 'sha256').hexdigest()
        return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, digest]
    except (OSError, ValueError):
        return None
