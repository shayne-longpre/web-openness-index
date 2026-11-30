"""Count host documents and text bytes in whole, uniformly selected Dolma 3 web shards."""

import argparse
import csv
import gzip
import hashlib
import io
import json
import subprocess
from collections import Counter
from pathlib import Path

from web_openness.corpus_hosts import source_host

REV = "689a3ea2d8217e64d73a5058913fa43ad15e81aa"
TREE = f"https://huggingface.co/api/datasets/allenai/dolma3_mix-6T/revision/{REV}?expand=siblings"
BASE = f"https://huggingface.co/datasets/allenai/dolma3_mix-6T/resolve/{REV}/"
SEED = "woi-release-1"
FRAME_SHA = "4c14f2b862edc5596bc87d3acb01c13ed541dfe411e928bfdd01e26be789088d"
SHARD_HASHES = [
    "bbb0a7de6ba5750b61197cb378906669068e3a7eef05bdd77913193952085567",
    "163a1f6b42c792caf76e108ad478a59cb7798475e6806f8413d308c751baff5a",
    "4eee68e97bad372bba61a90ddb90622a12a5b7acedc845ed64e16751ab561caa",
    "1ea895e8f162e608245b59443b395c79529deec3ceb7a549ef7db8927d5d3423",
]


def sample(tree: Path) -> tuple[int, list[str]]:
    paths = sorted(
        f["rfilename"]
        for f in json.loads(tree.read_bytes())["siblings"]
        if f["rfilename"].startswith("data/common_crawl-") and f["rfilename"].endswith(".jsonl.zst")
    )
    if hashlib.sha256(("\n".join(paths) + "\n").encode()).hexdigest() != FRAME_SHA:
        raise ValueError("incomplete or unexpected pinned web shard inventory")
    return len(paths), sorted(paths, key=lambda p: hashlib.sha256(f"{SEED}:{p}".encode()).digest())[
        : len(SHARD_HASHES)
    ]


def summarize(tree: Path, files: Path, output: Path) -> dict:
    population, selected = sample(tree)
    counts: list[Counter[str]] = []
    sizes: Counter[str] = Counter()
    receipt = []
    for name, expected in zip(selected, SHARD_HASHES, strict=True):
        path = files / name.removeprefix("data/").replace("/", "--")
        with path.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        if digest != expected:
            raise ValueError(f"wrong file: {path.name}")
        cluster: Counter[str] = Counter()
        with subprocess.Popen(["zstd", "-dc", "--", str(path)], stdout=subprocess.PIPE) as proc:
            assert proc.stdout is not None
            for line in proc.stdout:
                record = json.loads(line)
                host = source_host(record["metadata"])
                cluster[host] += 1
                sizes[host] += len(record["text"].encode("utf-8"))
            if proc.wait():
                raise ValueError(f"failed to decompress {path.name}")
        counts.append(cluster)
        receipt.append(
            {
                "url": BASE + name,
                "sha256": digest,
                "documents": cluster.total(),
                "compressed_bytes": path.stat().st_size,
            }
        )
    manifest = {
        "revision": REV,
        "scope": "common_crawl-* only",
        "population_shards": population,
        "tree_url": TREE,
        "frame_sha256": FRAME_SHA,
        "seed": SEED,
        "shards": receipt,
        "documents": sum(c.total() for c in counts),
        "text_bytes": sizes.total(),
        "missing_host_docs": sum(c[""] for c in counts),
        "missing_host_bytes": sizes[""],
    }
    table = io.StringIO(newline="")
    writer = csv.writer(table)
    writer.writerow(("host", *(f"docs_{n}" for n in range(len(counts))), "text_bytes"))
    for host in sorted(set(sizes) - {""}):
        writer.writerow((host, *(c[host] for c in counts), sizes[host]))
    raw = table.getvalue().encode()
    manifest["aggregate_sha256"] = hashlib.sha256(raw).hexdigest()
    output.mkdir(parents=True, exist_ok=False)
    (output / "hosts.csv.gz").write_bytes(gzip.compress(raw, mtime=0))
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    parser.add_argument("files", type=Path, help="directory containing the compressed shards")
    parser.add_argument("output", type=Path, help="new directory")
    args = parser.parse_args()
    print(json.dumps(summarize(args.tree, args.files, args.output), indent=2))
