"""Verify or fetch the fixed non-commercial regression corpus and optional local reranker."""
from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from pathlib import Path

import httpx
from defusedxml import ElementTree as ET

from service import ROOT, STATE

TEST = ROOT / "data/kb-medical-test"
LOCK = json.loads(Path(__file__).with_name("knowledge_assets.json").read_text())
MODEL = "https://modelscope.cn/models/BAAI/bge-reranker-v2-m3/resolve/master/"


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def ensure(path, url, expected, verify_only):
    if path.is_file():
        if digest(path) != expected:
            raise ValueError(f"Checksum mismatch, original left intact: {path.name}")
        return
    if verify_only:
        raise FileNotFoundError(path.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        partial = Path(folder) / path.name
        with httpx.stream("GET", url, follow_redirects=True, timeout=150) as response:
            response.raise_for_status()
            with partial.open("wb") as output:
                for block in response.iter_bytes(512 * 1024):
                    output.write(block)
        if digest(partial) != expected:
            raise ValueError(f"Source revision changed. Review before updating the lock: {path.name}")
        partial.replace(path)


def papers(verify_only):
    result = []
    for item in LOCK["papers"]:
        code, xml = item["pmcid"], item["xml"]
        path = TEST / "papers" / (code + ".xml")
        ensure(path, xml["url"], xml["sha256"], verify_only)
        root = ET.parse(path, forbid_entities=True, forbid_external=True)
        ids = {n.attrib.get("pub-id-type"): n.text for n in root.findall("./front/article-meta/article-id")}
        if (ids.get("pmid") != item["pmid"] or ids.get("doi", "").lower() != item["doi"].lower()
                or code not in ids.values() or root.find("./body") is None):
            raise ValueError(f"Unexpected paper identity: {code}")
        license_node = root.find(".//license")
        if license_node is None:
            raise ValueError(f"Review article license: {code}")
        details = dict(item, license_text=" ".join(license_node.itertext()),
                       table_count=len(root.findall(".//table-wrap")), figure_count=len(root.findall(".//fig")))
        result.append(details)
        print(code, item["doi"], "OK")
    manifest = TEST / "manifest.json"
    if not verify_only and not manifest.exists():
        manifest.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    existing = json.loads(manifest.read_text())
    if [{k: item[k] for k in LOCK["papers"][0]} for item in existing] != LOCK["papers"]:
        raise ValueError("Unexpected local manifest. Keep the test corpus separate from other files.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--papers", action="store_true")
    parser.add_argument("--reranker", action="store_true")
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    if not (args.papers or args.reranker):
        parser.error("Choose --papers and/or --reranker")
    if args.papers:
        papers(args.verify_only)
    if args.reranker:
        for name, sha in LOCK["reranker"].items():
            ensure(STATE / "reranker" / name, MODEL + name, sha, args.verify_only)
            print(name, "OK")


if __name__ == "__main__":
    main()
