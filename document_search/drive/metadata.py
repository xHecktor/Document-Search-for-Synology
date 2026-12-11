"""Metadata-only Windows path inspection, including cloud reparse points."""

import ntpath
import os
from pathlib import PureWindowsPath

FILE_ATTRIBUTE_PINNED = 0x00080000
FILE_ATTRIBUTE_UNPINNED = 0x00100000

ONLINE_ATTRIBUTES = 0x1000 | 0x40000 | 0x400000
LINK_TAGS = {0xA0000003, 0xA000000C}  # Junction / symbolic link.
CLOUD_TAG = 0x9000001A


def metadata_realpath(path, *, lstat=None, readlink=None, tag_lookup=None):
    """Resolve name-surrogate links without opening cloud files for content.

    os.path.realpath on Windows may open the final file to obtain its name.
    lstat/readlink inspect reparse metadata instead. Unknown reparse providers
    fail closed; cloud tags CLOUD through CLOUD_F are not name surrogates.
    """
    lstat, readlink = lstat or os.lstat, readlink or os.readlink
    path = ntpath.normpath(path)
    for _ in range(40):
        parts = PureWindowsPath(path).parts
        if not PureWindowsPath(path).is_absolute():
            raise ValueError("Absolute Windows path required")
        current = parts[0]
        for index, part in enumerate(parts):
            if index:
                current = ntpath.join(current, part)
            info = lstat(current)
            tag = getattr(info, "st_reparse_tag", 0)
            if not tag and getattr(info,"st_file_attributes",0)&0x400 and tag_lookup:
                native=tag_lookup(current)
                tag=native.reparse_tag or 0
            if tag in LINK_TAGS:
                target = readlink(current)
                if target.startswith("\\\\?\\UNC\\"):
                    target = "\\\\" + target[8:]
                elif target.startswith("\\\\?\\"):
                    target = target[4:]
                    if not PureWindowsPath(target).is_absolute() or not ntpath.splitdrive(target)[0].endswith(":"):
                        raise ValueError("Non-filesystem link target refused")
                if target.startswith(("\\\\.\\", "\\\\?\\")):
                    raise ValueError("Device link target refused")
                target = ntpath.join(ntpath.dirname(current), target)
                path = ntpath.normpath(ntpath.join(target, *parts[index + 1:]))
                break
            if tag and (tag & 0xFFFF0FFF) != CLOUD_TAG:
                raise ValueError("Unknown reparse point")
            if not tag and getattr(info, "st_file_attributes", 0) & 0x400:
                raise ValueError("Reparse tag unavailable")
        else:
            return current
    raise ValueError("Too many symbolic links")
