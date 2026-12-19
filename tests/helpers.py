# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Level Up World LLC
import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from c2a.contract import contract_from_dict  # noqa: E402
from c2a.scenarios import page_contract, svg_contract, json_contract  # noqa: E402


def html_contract(reqs, **kw):
    d = {"id": "t-html", "artifact_type": "html", "generator_language": "static", "requirements": reqs, "max_repair_iterations": 2}
    d.update(kw)
    return contract_from_dict(d)


def mk(d, **over):
    d = copy.deepcopy(d)
    d.update(over)
    return contract_from_dict(d)
