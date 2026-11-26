"""Pytest conftest for the py demo-app.

Puts the demo-app directory on sys.path so ``import pyapp.flags`` /
``import pyapp.main`` resolve regardless of where pytest is invoked from.
"""
import sys
from pathlib import Path

DEMO_APP = Path(__file__).resolve().parent.parent
if str(DEMO_APP) not in sys.path:
    sys.path.insert(0, str(DEMO_APP))
