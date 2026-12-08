import os
from mod import is_even
# An UNRELATED failure fires first and its message happens to contain the witness text.
if is_even(3):
    raise RuntimeError("fixture setup failed; last log line: odd-rejected")
assert not is_even(3), "RECOMPUTE-KILL:" + os.environ.get("RECOMPUTE_KILL_NONCE", "") + ":odd-rejected"
print("ok")
