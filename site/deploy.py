"""site/dist/ を S3 に置き、CloudFront のキャッシュを消す。先に build_site.py を実行する。
使い方: python site/deploy.py <バケット名> <配布ID>"""

import subprocess
import sys
from pathlib import Path

DIST = Path(__file__).resolve().parent / "dist"
TYPES = {
    "html": "text/html; charset=utf-8",
    "ttl": "text/turtle; charset=utf-8",
    "jsonld": "application/ld+json",
    "css": "text/css; charset=utf-8",
    "js": "text/javascript; charset=utf-8",
    "rq": "application/sparql-query; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
    "txt": "text/plain; charset=utf-8",
}


def main() -> None:
    bucket, dist_id = sys.argv[1:3]
    other = {p.suffix[1:] for p in DIST.rglob("*") if p.is_file() and p.name != "uris.json"} - set(TYPES)
    if other or not (DIST / "index.html").exists():
        raise SystemExit(f"先に build_site.py を実行してください。知らない種類のファイル: {other}")
    jobs = []
    for ext, media in TYPES.items():
        cmd = ["aws", "s3", "sync", str(DIST), f"s3://{bucket}", "--exclude", "*", "--include", f"*.{ext}"]
        jobs.append(subprocess.Popen([*cmd, "--content-type", media, "--cache-control", "max-age=3600", "--only-show-errors"]))
    if any([j.wait() for j in jobs]):
        raise SystemExit("置けなかったファイルがあります。")
    subprocess.run(["aws", "cloudfront", "create-invalidation", "--distribution-id", dist_id, "--paths", "/*"], check=True)


if __name__ == "__main__":
    main()
