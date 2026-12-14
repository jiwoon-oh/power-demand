"""Bundle committed lab code and verified public sample files for offline transfer to EC2."""

import hashlib
import io
import json
import re
import subprocess
import tarfile
from pathlib import Path

from .load_phase3_sample import DEFAULT_ARCHIVE

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / ".local" / "grid-phase4-lab.tar.gz"
CODE_PATHS = (
    "airflow", "dbt", "src",
    "docs/phase-0/audit_iso_ne_coverage.py", "docs/phase-0/audit_noaa_gfs_coverage.py",
    "docs/phase-0/replay_noaa_gfs_sample.py",
)


def add_bytes(bundle, name, body, mode=0o644):
    member = tarfile.TarInfo(name)
    member.size = len(body)
    member.mode = mode
    bundle.addfile(member, io.BytesIO(body))


def main():
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    code = subprocess.check_output(["git", "archive", "--format=tar", revision, "--", *CODE_PATHS], cwd=ROOT)
    receipts = sorted((DEFAULT_ARCHIVE / "receipts").glob("*.json"))
    if len(receipts) != 102:
        raise ValueError(f"Expected the 102 Phase 1 sample receipts, found {len(receipts)}")

    OUTPUT.parent.mkdir(exist_ok=True)
    temporary = OUTPUT.with_suffix(".tmp")
    try:
        with tarfile.open(temporary, "w:gz") as bundle, tarfile.open(fileobj=io.BytesIO(code)) as committed:
            for member in committed:
                if member.isfile():
                    add_bytes(bundle, f"project/{member.name}", committed.extractfile(member).read(), member.mode)
            add_bytes(bundle, "project/REVISION", (revision + "\n").encode())
            runs = tarfile.TarInfo("archive/runs")
            runs.type = tarfile.DIRTYPE
            runs.mode = 0o755
            bundle.addfile(runs)
            included = set()
            for receipt in receipts:
                contents = receipt.read_bytes()
                evidence = json.loads(contents)
                digest = evidence["sha256"]
                if not re.fullmatch(r"[0-9a-f]{64}", digest):
                    raise ValueError(f"Invalid digest in {receipt.name}")
                body = (DEFAULT_ARCHIVE / "objects" / digest).read_bytes()
                if len(body) != evidence["bytes"] or hashlib.sha256(body).hexdigest() != digest:
                    raise ValueError(f"Archive verification failed for {receipt.name}")
                if digest not in included:
                    add_bytes(bundle, f"archive/objects/{digest}", body)
                    included.add(digest)
                add_bytes(bundle, f"archive/receipts/{receipt.name}", contents)
        temporary.replace(OUTPUT)
    finally:
        temporary.unlink(missing_ok=True)
    with OUTPUT.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    OUTPUT.with_name(OUTPUT.name + ".sha256").write_text(f"{digest}  {OUTPUT.name}\n", encoding="ascii", newline="\n")
    print(f"Created {OUTPUT.name} from {revision[:7]} with {len(receipts)} receipts and {len(included)} objects.")


if __name__ == "__main__":
    main()
