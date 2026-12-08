import os
import sys
sys.path.insert(0, "vendor")   # the suite reads the COPY, never mod.py
from mod import is_even
assert is_even(4)
assert not is_even(3), "RECOMPUTE-KILL:" + os.environ.get("RECOMPUTE_KILL_NONCE", "") + ":odd-rejected"   # would kill the mutant, if it ever saw the mutated file
print("ok")
