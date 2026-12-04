import os, sys
from mod import is_even
# The token is split across the two streams: stdout ends mid-token, stderr carries the last
# character. Neither stream has a line that is the token; only gluing them together makes one.
if is_even(3):
    t = "RECOMPUTE-KILL:" + os.environ.get("RECOMPUTE_KILL_NONCE", "") + ":odd-rejected"
    sys.stdout.write(t[:-1]); sys.stdout.flush()
    sys.stderr.write(t[-1]); sys.exit(1)
print("ok")
