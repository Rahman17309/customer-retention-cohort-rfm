"""Check that a rebuild reproduces the committed results.

    bash run_all.sh && python src/verify_rebuild.py

Compares every committed data file under data/ (cleaned Parquet tables, the DQ log and validation
report, dashboard marts and impact outputs) in the working tree with the version committed at HEAD.
The raw UCI zip is not committed; src/download_data.py already checks them by SHA-256.
  * CSV and Parquet: same columns, same rows in the same order, text identical, numbers equal
    to 12 significant digits (library upgrades can move the last binary digit of a float);
  * notebooks: every printed / displayed text output identical, and no cell raised an error.
Charts, the dashboard HTML and notebook metadata are presentation and are not compared byte by
byte (plotting libraries embed versions and random element ids).

Exits non-zero if anything differs, so it can gate a CI job.
"""
import io
import subprocess
import sys
from pathlib import Path

import nbformat
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
ATOL = 1e-9   # absolute, for values near zero
RTOL = 1e-12  # relative, for large values (£16.4m of revenue can move by ~1e-9 in the last bit)


def committed(path: str) -> bytes | None:
    try:
        return subprocess.check_output(["git", "show", f"HEAD:{path}"], cwd=ROOT, stderr=subprocess.DEVNULL)
    except subprocess.CalledProcessError:
        return None


def read(raw: bytes | Path, suffix: str) -> pd.DataFrame:
    src = io.BytesIO(raw) if isinstance(raw, bytes) else raw
    return pd.read_parquet(src) if suffix == ".parquet" else pd.read_csv(src, keep_default_na=False, dtype=str)


def compare_table(path: Path) -> tuple[str, str]:
    rel = path.relative_to(ROOT).as_posix()
    old_raw = committed(rel)
    if old_raw is None:
        return "new", "not in HEAD"
    if path.suffix == ".csv" and old_raw == path.read_bytes():
        return "same", "byte-identical"
    old, new = read(old_raw, path.suffix), read(path, path.suffix)
    if list(old.columns) != list(new.columns) or len(old) != len(new):
        return "DIFF", f"shape {old.shape} -> {new.shape}"
    max_diff = 0.0
    for col in old.columns:
        a, b = old[col], new[col]
        an, bn = pd.to_numeric(a, errors="coerce"), pd.to_numeric(b, errors="coerce")
        if not (a.isna().to_numpy() == b.isna().to_numpy()).all():
            return "DIFF", f"missing values differ in column {col!r}"
        numeric = an.notna() & bn.notna()
        text = ~numeric & a.notna()
        if not (a[text].astype(str).to_numpy() == b[text].astype(str).to_numpy()).all():
            return "DIFF", f"text differs in column {col!r}"
        if numeric.any():
            x, y = an[numeric].to_numpy(float), bn[numeric].to_numpy(float)
            if not np.allclose(x, y, rtol=RTOL, atol=ATOL):
                return "DIFF", f"numbers differ in column {col!r} by up to {np.max(np.abs(x - y)):.3g}"
            max_diff = max(max_diff, float(np.max(np.abs(x - y))))
    if max_diff > 0.005:  # never accept a difference of half a penny, whatever the scale
        return "DIFF", f"numbers differ by up to {max_diff:.3g}"
    return "same", f"content equal (max float diff {max_diff:.1e})"


def notebook_texts(nb) -> list[str]:
    """One entry per code cell: its printed text followed by its displayed results, in order.

    Consecutive print() calls are joined, because Jupyter splits the same printed text into a
    different number of stream chunks depending on timing (seen between ipykernel versions)."""
    out = []
    for cell in nb.cells:
        if cell.cell_type != "code":
            continue
        parts: list[str] = []
        for o in cell.get("outputs", []):
            if o.output_type == "stream":
                if parts and parts[-1].startswith("STREAM "):
                    parts[-1] += o.text
                else:
                    parts.append("STREAM " + o.text)
            elif o.output_type == "error":
                parts.append(f"\x00ERROR {o.ename}")
            elif "text/plain" in o.get("data", {}):
                parts.append(o["data"]["text/plain"])
        out.append("\n".join(parts))
    return out


def compare_notebook(path: Path) -> tuple[str, str]:
    rel = path.relative_to(ROOT).as_posix()
    old_raw = committed(rel)
    new = notebook_texts(nbformat.read(path, as_version=4))
    if any("\x00ERROR " in t for t in new):
        return "DIFF", "a cell raised an error"
    if old_raw is None:
        return "new", "not in HEAD"
    old = notebook_texts(nbformat.reads(old_raw.decode(), as_version=4))
    if old == new:
        return "same", f"{len(new)} text outputs identical"
    changed = sum(a != b for a, b in zip(old, new)) + abs(len(old) - len(new))
    return "DIFF", f"{changed} of {max(len(old), len(new))} text outputs differ"


def main() -> int:
    tables = sorted(p for p in (ROOT / "data").rglob("*") if p.suffix in {".csv", ".parquet"} and "raw" not in p.parts)
    notebooks = sorted((ROOT / "notebooks").glob("*.ipynb"))
    results = [(p, *compare_table(p)) for p in tables] + [(p, *compare_notebook(p)) for p in notebooks]
    width = max(len(p.relative_to(ROOT).as_posix()) for p, *_ in results)
    for p, status, detail in results:
        print(f"{status:>4}  {p.relative_to(ROOT).as_posix():<{width}}  {detail}")
    bad = [r for r in results if r[1] == "DIFF"]
    print(f"\n{len(results) - len(bad)}/{len(results)} files reproduce "
          f"({len(tables)} data files, {len(notebooks)} notebooks)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
