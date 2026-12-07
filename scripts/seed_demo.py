"""Seed reproducible demo fixtures (synthetic DRHP PDF + sample CycloneDX SBOM) in outputs/demo/.

Usage:
    python scripts/seed_demo.py          # create/refresh demo files in outputs/demo/
    python scripts/seed_demo.py --clean  # wipe runtime outputs (DB, logs, drafts) first, then seed demo files
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.synthetic_drhp import build_messy_synthetic_drhp_pdf, build_synthetic_drhp_pdf, build_synthetic_drhp_text  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--clean", action="store_true", help="Remove runtime DB, logs, and generated drafts before seeding.")
    args = parser.parse_args()

    out_dir = ROOT / "outputs"
    if args.clean and out_dir.exists():
        for child in out_dir.iterdir():
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink(missing_ok=True)

    demo_dir = out_dir / "demo"
    demo_dir.mkdir(parents=True, exist_ok=True)

    (demo_dir / "synthetic_drhp.pdf").write_bytes(build_synthetic_drhp_pdf())
    (demo_dir / "synthetic_drhp_messy.pdf").write_bytes(build_messy_synthetic_drhp_pdf())
    (demo_dir / "synthetic_drhp.txt").write_text(build_synthetic_drhp_text(), encoding="utf-8")

    sbom = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "metadata": {"component": {"name": "AU Customer Portal (Sample)"}},
        "components": [
            {
                "name": "log4j-core",
                "version": "2.14",
                "supplier": {"name": "Vendor A (Apache)"},
                "properties": [
                    {"name": "asset", "value": "Customer web portal"},
                    {"name": "fourth_party", "value": "Cloudflare CDN (sample)"},
                    {"name": "internet_facing", "value": "1"},
                    {"name": "criticality", "value": "1.0"},
                ],
            },
            {
                "name": "libwebp",
                "version": "1.3.1",
                "supplier": {"name": "Vendor B (OSS)"},
                "properties": [
                    {"name": "asset", "value": "Statement PDF service"},
                    {"name": "fourth_party", "value": "Upstream OSS Mirror"},
                    {"name": "internet_facing", "value": "1"},
                    {"name": "criticality", "value": "0.7"},
                ],
            },
            {
                "name": "cryptography",
                "version": "42.0.0",
                "supplier": {"name": "PyCA"},
                "properties": [
                    {"name": "asset", "value": "Token Signing Service"},
                    {"name": "internet_facing", "value": "0"},
                    {"name": "criticality", "value": "0.8"},
                ],
            },
        ],
    }
    (demo_dir / "sample_sbom_cyclonedx.json").write_text(json.dumps(sbom, indent=2), encoding="utf-8")
    print(f"Seeded clean demo assets in {demo_dir}")


if __name__ == "__main__":
    main()
