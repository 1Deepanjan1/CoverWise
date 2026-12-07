"""Run INSIDE a CoverWise service container by scripts/ci/live-tests.sh (as the image's own user):

    python - <dir> <phase>  < scripts/ci/storage_check.py

Checks that a document volume belongs to the service user (uid/gid 10001), has mode 0700, holds nothing owned by
anyone else (such as a stray root-owned file from before the ownership fix) and can be written, read and deleted.
Leaves a small `.persist-<phase>` marker so the script can check later that the files survived restarts.
"""

import os
import stat
import sys
import uuid

SERVICE_UID = SERVICE_GID = 10001


def main(directory: str, phase: str) -> None:
    assert os.getuid() == SERVICE_UID, f"service runs as uid {os.getuid()}, expected {SERVICE_UID}"
    st = os.stat(directory)
    assert (st.st_uid, st.st_gid) == (SERVICE_UID, SERVICE_GID), f"{directory} owned by {st.st_uid}:{st.st_gid}"
    mode = stat.S_IMODE(st.st_mode)
    assert mode == 0o700, f"{directory} has mode {oct(mode)}, expected 0o700"
    for root, dirs, files in os.walk(directory):
        for name in dirs + files:
            path = os.path.join(root, name)
            s = os.lstat(path)
            assert (s.st_uid, s.st_gid) == (SERVICE_UID, SERVICE_GID), f"{path} owned by {s.st_uid}:{s.st_gid}"
    probe = os.path.join(directory, f".probe-{uuid.uuid4().hex}")
    with open(probe, "w", encoding="utf-8") as fh:
        fh.write("ok")
    with open(probe, encoding="utf-8") as fh:
        assert fh.read() == "ok"
    os.remove(probe)
    with open(os.path.join(directory, f".persist-{phase}"), "w", encoding="utf-8") as fh:
        fh.write(phase)
    print(f"  {directory}: owner {SERVICE_UID}:{SERVICE_GID}, mode 0700, writable ({phase})")


if __name__ == "__main__":
    try:
        main(sys.argv[1], sys.argv[2])
    except AssertionError as exc:
        print(f"  STORAGE CHECK FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
