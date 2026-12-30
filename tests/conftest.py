import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("LOYD_AUDIT_LOG", "off")    # tests opt in per-case
os.environ.setdefault("LOYD_READONLY_USER", "off")   # dropping to nobody is tested in test_secretguard.py
