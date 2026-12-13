"""
release.py — QGISRed local release script (for testing a build; it does not publish anything)

Usage:
    python scripts/release.py             # asks for version manually
    python scripts/release.py --beta      # suggests patch+1  (0.17.3 → 0.17.4)
    python scripts/release.py --official  # suggests minor+1  (0.17.3 → 0.18.0)

It writes the new version in metadata.txt and qgisred.py (DependenciesVersion) and builds the
plugin ZIP with MakeZip.bat, next to the repository folder. The ZIP is NOT uploaded: to publish it,
commit and push the version change and run the "Release" workflow on GitHub (Actions > Release),
which builds the same ZIP and publishes it as a release; the server downloads it from there.
"""

import re
import sys
import subprocess
from pathlib import Path

# ── Paths ─────────────────────────────────────────────────────────────────────
SCRIPTS_DIR = Path(__file__).resolve().parent
REPO_ROOT   = SCRIPTS_DIR.parent
METADATA    = REPO_ROOT / "metadata.txt"
QGISRED_PY  = REPO_ROOT / "qgisred.py"
MAKEZIP_BAT = SCRIPTS_DIR / "MakeZip.bat"


# ── Version helpers ───────────────────────────────────────────────────────────

def read_current_version() -> str:
    text = METADATA.read_text(encoding="utf-8")
    m = re.search(r"^version=(.+)$", text, re.MULTILINE)
    if not m:
        raise RuntimeError("version= not found in metadata.txt")
    return m.group(1).strip()


def suggest_version(current: str, mode: str) -> str:
    parts = current.split(".")
    if len(parts) != 3:
        return current
    major, minor, patch = int(parts[0]), int(parts[1]), int(parts[2])
    if mode == "--beta":
        return f"{major}.{minor}.{patch + 1}"
    if mode == "--official":
        return f"{major}.{minor + 1}.0"
    return current


def dependencies_version(version: str) -> str:
    """Convert plugin version to DependenciesVersion format.

    0.17.3  →  1.0.17.3
    (strips leading '0.', prepends '1.0.')
    """
    without_leading = re.sub(r"^0\.", "", version)
    return f"1.0.{without_leading}"


# ── File update helpers ───────────────────────────────────────────────────────

def update_metadata_version(new_version: str):
    text = METADATA.read_text(encoding="utf-8")
    updated = re.sub(r"^(version=).+$", rf"\g<1>{new_version}", text, flags=re.MULTILINE)
    METADATA.write_text(updated, encoding="utf-8")
    print(f"  metadata.txt        version={new_version}")


def update_qgisred_dependencies(new_version: str):
    dep_ver = dependencies_version(new_version)
    text = QGISRED_PY.read_text(encoding="utf-8")
    updated = re.sub(
        r'(DependenciesVersion\s*=\s*")[^"]+(")',
        rf'\g<1>{dep_ver}\g<2>',
        text,
    )
    QGISRED_PY.write_text(updated, encoding="utf-8")
    print(f"  qgisred.py          DependenciesVersion = \"{dep_ver}\"")


# ── ZIP generation ────────────────────────────────────────────────────────────

def run_makezip() -> Path:
    print("\n[2/2] Generating ZIP...")
    result = subprocess.run(
        [str(MAKEZIP_BAT)],
        shell=True,
        cwd=str(REPO_ROOT),
    )
    if result.returncode != 0:
        raise RuntimeError(f"MakeZip.bat exited with code {result.returncode}")
    # MakeZip places the file in the parent of REPO_ROOT
    version = read_current_version()
    zip_path = REPO_ROOT.parent / f"QGISRed_v{version}.zip"
    if not zip_path.exists():
        raise RuntimeError(f"Expected ZIP not found: {zip_path}")
    print(f"  ZIP created: {zip_path}")
    return zip_path


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode not in ("", "--beta", "--official"):
        print(f"Unknown argument: {mode}")
        print("Usage: python release.py [--beta | --official]")
        sys.exit(1)

    # 1. Read & confirm version
    current = read_current_version()
    suggestion = suggest_version(current, mode)
    print(f"\nCurrent version : {current}")
    if mode:
        print(f"Suggested ({mode[2:]:8s}): {suggestion}")
    prompt = f"New version [{suggestion}]: " if mode else "New version: "
    raw = input(prompt).strip()
    new_version = raw if raw else suggestion

    if not re.fullmatch(r"\d+\.\d+\.\d+", new_version):
        print(f"Invalid version format: {new_version}  (expected X.Y.Z)")
        sys.exit(1)

    # 2. Update files
    print(f"\n[1/2] Updating version to {new_version} ...")
    update_metadata_version(new_version)
    update_qgisred_dependencies(new_version)

    # 3. Generate ZIP
    zip_path = run_makezip()

    print(f"\nDone. Local ZIP (not uploaded): {zip_path}")
    print("To publish: commit and push the version change, then run Actions > Release on GitHub.")


if __name__ == "__main__":
    main()
