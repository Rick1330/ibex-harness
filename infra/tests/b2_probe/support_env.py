"""Where the probe modules live, and the two identities the fakes know.

The probe modules are loaded by path, so a test run exercises the working tree's
probe code and never an installed copy. The tenant constants below are the only
credentials the fake installation recognises.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

INFRA = Path(__file__).resolve().parents[2]
PROBES = INFRA / "scripts" / "probes"
if str(PROBES) not in sys.path:
    sys.path.insert(0, str(PROBES))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


b2_probe = _load("ibex_b2_probe", PROBES / "b2_probe.py")
b2_memory_client = _load("ibex_b2_memory_client_for_probe", PROBES / "b2_memory_client.py")

ORG_A = "11111111-1111-4111-8111-111111111111"
AGENT_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
ORG_B = "22222222-2222-4222-8222-222222222222"
AGENT_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
PAT_A = "pat-a-secret-value-0001"
PAT_B = "pat-b-secret-value-0002"
