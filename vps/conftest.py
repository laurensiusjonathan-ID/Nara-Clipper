"""Ensure vps/ modules resolve to the vps/ copies even when pytest is invoked
from the repo root (root tests/ import root config/core into sys.modules)."""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for _name in ("config", "core", "main_pipeline", "job_flow", "metadata_gen",
              "dashboard_service", "oauth_flow"):
    sys.modules.pop(_name, None)
