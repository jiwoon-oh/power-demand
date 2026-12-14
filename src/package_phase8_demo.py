"""Build the private one-day EC2 demo package from a verified frozen export."""

import argparse
from hashlib import file_digest
import io
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory

from src.phase8_demo import make_reference


ROOT = Path(__file__).resolve().parents[1]
FILES = (
    "airflow/compose.phase8.yaml", "airflow/phase8-demo.sh", "airflow/phase8-dags/phase8_integrated_demo.py",
    "src/phase8_demo.py", "src/phase6_forecast.py", "src/phase6_evaluation.py",
    "src/phase5_final.py", "src/phase5_validation.py", "src/replay_operating_day.py",
    "src/load_phase3_sample.py", "src/collect_sample.py",
    "docs/phase-0/audit_iso_ne_coverage.py", "docs/phase-0/audit_noaa_gfs_coverage.py",
    "docs/phase-0/replay_noaa_gfs_sample.py",
)


def add_file(archive, name, source):
    content = source.read_bytes().replace(b"\r\n", b"\n")
    entry = tarfile.TarInfo(name)
    entry.size = len(content)
    entry.mode = 0o755 if name.endswith(".sh") else 0o644
    archive.addfile(entry, io.BytesIO(content))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    args = parser.parse_args()
    output = ROOT / ".local/phase8/grid-phase8-demo.tar.gz"
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as staging:
        work = Path(staging)
        reference = work / "demo-reference.json"
        make_reference(args.bundle, reference)
        packed = work / output.name
        dbt_files = sorted(
            path for path in (ROOT / "dbt").rglob("*")
            if path.is_file() and path.suffix in (".sql", ".yml", ".txt")
            and not {"target", "logs", "dbt_packages"}.intersection(path.parts)
        )
        with tarfile.open(packed, "w:gz") as archive:
            for name in FILES:
                add_file(archive, name, ROOT / name)
            for path in dbt_files:
                add_file(archive, path.relative_to(ROOT).as_posix(), path)
            add_file(archive, reference.name, reference)
        with packed.open("rb") as stream:
            digest = file_digest(stream, "sha256").hexdigest()
        check = work / (output.name + ".sha256")
        check.write_text(f"{digest}  {output.name}\n", encoding="ascii", newline="\n")
        packed.replace(output)
        check.replace(output.with_name(check.name))
    print(f"{output.name}: built archive and checksum for one operating day")


if __name__ == "__main__":
    main()
