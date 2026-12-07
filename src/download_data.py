"""Download the UCI Online Retail II dataset into data/raw/ and verify it.

Source: Chen, D. (2019). Online Retail II. UCI Machine Learning Repository,
https://doi.org/10.24432/C5CG6D (CC BY 4.0). Every transaction of a UK-based, registered,
non-store online retailer of all-occasion gift-ware between 1 Dec 2009 and 9 Dec 2011.
Many of its customers are wholesalers.

UCI ships the data as one Excel workbook with two sheets (2009-2010 and 2010-2011). For a
one-command rebuild this script downloads a CSV export of both sheets, published by the
University of Pretoria DSFSI group (github.com/dsfsi/dsfsi-datasets), pinned to one commit,
and checks the zip and the CSV inside it against a SHA-256 hash and byte size. If a file ever
differs from what this analysis was built on, the script stops.

Run:  python src/download_data.py [--verify-only]
"""
from __future__ import annotations

import hashlib
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
COMMIT = "5914175ffbb5a37ba1b229aeff2fa1040d3d6ca0"
URL = (f"https://media.githubusercontent.com/media/dsfsi/dsfsi-datasets/{COMMIT}/"
       "data/cos781/online_retail_II.csv.zip")

ZIP = ("online_retail_II.csv.zip", 15_217_139,
       "cd8933885509825c8e78db04d697c58e62909ded854c4084e094bd31f7e417cc")
CSV = ("online_retail_II.csv", 94_850_204,
       "32569a66f3842a82b0d8c4d63b263c5d98a76bde5d1f65c6c01bf457e541d3a9")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def ok(path: Path, size: int, digest: str) -> bool:
    return path.exists() and path.stat().st_size == size and sha256(path) == digest


def main(verify_only: bool = False) -> int:
    RAW.mkdir(parents=True, exist_ok=True)
    zpath, cpath = RAW / ZIP[0], RAW / CSV[0]
    if not ok(zpath, *ZIP[1:]) and not verify_only:
        print(f"downloading {ZIP[0]} (pinned commit {COMMIT[:7]}) ...", flush=True)
        urllib.request.urlretrieve(URL, zpath)
    if ok(zpath, *ZIP[1:]) and not ok(cpath, *CSV[1:]) and not verify_only:
        with zipfile.ZipFile(zpath) as z:
            z.extract(CSV[0], RAW)
    bad = []
    for path, (name, size, digest) in [(zpath, ZIP), (cpath, CSV)]:
        status = "ok" if ok(path, size, digest) else "MISMATCH"
        if status != "ok":
            bad.append(name)
        print(f"{status:8s} {name:28s} {size:>12,d} bytes")
    if bad:
        print(f"\n{len(bad)} file(s) missing or different from the pinned version: {bad}")
        return 1
    print("\nboth files verified against pinned SHA-256 hashes")
    return 0


if __name__ == "__main__":
    sys.exit(main(verify_only="--verify-only" in sys.argv))
