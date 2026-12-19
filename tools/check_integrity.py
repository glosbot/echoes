"""Check that the hash-bound files of the example families are byte-identical to what their manifests record.

A Git checkout that rewrites line endings would change these hashes (see .gitattributes). Run from anywhere:

    python tools/check_integrity.py

Prints one line per file and exits 1 on the first mismatch list.
"""
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ICE = os.path.join(ROOT, "families", "icefinder")


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def main():
    bad, n = [], 0
    with open(os.path.join(ICE, "00_base_parts", "manifest.json"), encoding="utf-8") as f:
        manifest = json.load(f)
    hashes = manifest.get("files_sha256")
    if not isinstance(hashes, dict) or not hashes:
        print("00_base_parts/manifest.json has no files_sha256 table")
        return 1
    for name, want in sorted(hashes.items()):
        n += 1
        path = os.path.join(ICE, "00_base_parts", name)
        got = sha(path) if os.path.isfile(path) else "missing"
        print("%s  %s" % ("ok " if got == want else "BAD", name))
        if got != want:
            bad.append((name, want, got))
    contract = os.path.join(ICE, "00_contract", "mechanical_interface.json")
    with open(os.path.join(ICE, "00_contract", "mechanical_interface.sha256"), encoding="utf-8") as f:
        want = f.read().split()[0].strip()
    n += 1
    got = sha(contract)
    print("%s  mechanical_interface.json" % ("ok " if got == want else "BAD"))
    if got != want:
        bad.append(("mechanical_interface.json", want, got))
    if bad:
        for name, want, got in bad:
            print("MISMATCH %s: manifest %s, file %s" % (name, want, got))
        print("INTEGRITY:{\"pass\": false, \"checked\": %d, \"bad\": %d}" % (n, len(bad)))
        return 1
    print("INTEGRITY:{\"pass\": true, \"checked\": %d, \"bad\": 0}" % n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
