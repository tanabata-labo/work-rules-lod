"""Lambda に置く zip を作る（Linux x86_64・Python 3.12 の部品を入れる）。使い方: uv run python build_zip.py"""

import shutil
import subprocess
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT, OUT = HERE.parent, HERE / "build"
PKG = OUT / "package"

shutil.rmtree(OUT, ignore_errors=True)
PKG.mkdir(parents=True)
req = OUT / "requirements.txt"
subprocess.run(["uv", "export", "-q", "--frozen", "--no-dev", "--no-emit-project", "-o", str(req)], cwd=HERE, check=True)
subprocess.run(
    ["uv", "pip", "install", "-q", "--target", str(PKG), "--python-platform", "x86_64-manylinux_2_34"]
    + ["--python-version", "3.12", "--only-binary", ":all:", "-r", str(req)],
    check=True,
)
shutil.copytree(HERE / "work_rules_lod", PKG / "work_rules_lod", ignore=shutil.ignore_patterns("__pycache__"))
(PKG / "data").mkdir()
for n in ("data.ttl", "text.ttl", "vocabulary.ttl", "ontology.ttl", "LICENSE", "README.md"):
    shutil.copyfile(ROOT / n, PKG / "data" / n)
target = OUT / "work-rules-lod.zip"
with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
    for p in sorted(PKG.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            # 日時をそろえ、中身が同じなら同じ zip になるようにする
            info = zipfile.ZipInfo(p.relative_to(PKG).as_posix(), (2026, 1, 1, 0, 0, 0))
            info.external_attr, info.compress_type = 0o644 << 16, zipfile.ZIP_DEFLATED
            z.writestr(info, p.read_bytes())
size = sum(p.stat().st_size for p in PKG.rglob("*") if p.is_file())
print(f"{target} {target.stat().st_size / 1e6:.1f}MB（展開すると {size / 1e6:.0f}MB。上限は 250MB）")
