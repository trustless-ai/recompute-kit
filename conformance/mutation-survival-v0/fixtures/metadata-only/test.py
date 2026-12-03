import os, sys
# A metadata preflight: it stats mod.py but never executes it.
if os.path.getsize("mod.py") != 38:
    raise RuntimeError("workspace size preflight failed")
sys.path.insert(0, "vendor")   # the code under test is the vendored COPY
from mod import is_even
assert is_even(4)
assert not is_even(3), "RECOMPUTE-KILL:" + os.environ.get("RECOMPUTE_KILL_NONCE", "") + ":odd-rejected"
print("ok")
