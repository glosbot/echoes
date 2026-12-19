"""Contract generator entry point: contract 0.4 (two boards, typed zones, schema mechanical_interface_v2.schema.json) via make_contract_v03.py.

Writes 00_contract/mechanical_interface.json + .sha256 + cad_plan_v03.json, deterministically (no timestamps).  Inputs are read
from 00_contract/inputs/ (see make_contract_v03.INPUTS); the base reference numbers from 00_contract/base_reference.json and
00_contract/base_import.json (05_tests/derive_base_poses.py).
Run:  python -B -X utf8 make_contract.py
(The superseded contract 0.1 is not part of this family.)
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def main(argv=None):
    sys.path.insert(0, HERE)
    import make_contract_v03 as V3
    return V3.main()


if __name__ == "__main__":
    main()
