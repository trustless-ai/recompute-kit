import os
from mod import is_even
# A DIFFERENT assertion fires first. Its token names a longer witness that merely starts with the
# declared one, so the declared token is a prefix of the output line, never the whole line.
nonce = os.environ.get("RECOMPUTE_KILL_NONCE", "")
assert not is_even(3), "RECOMPUTE-KILL:" + nonce + ":odd-rejected-by-another-assertion"
print("ok")
