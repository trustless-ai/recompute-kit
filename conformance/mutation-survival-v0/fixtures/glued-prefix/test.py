import os
from mod import is_even
# A DIFFERENT assertion fires first. Its message ends with this run's token glued to a longer word,
# so the line ends with the token but no frame separator precedes it: not this witness's token.
nonce = os.environ.get("RECOMPUTE_KILL_NONCE", "")
assert not is_even(3), "NOT-RECOMPUTE-KILL:" + nonce + ":odd-rejected"
print("ok")
