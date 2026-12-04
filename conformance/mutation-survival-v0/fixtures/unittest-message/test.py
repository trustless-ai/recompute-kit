import os, unittest
from mod import is_even
# The intended assertion fires and carries this run's token as its msg. unittest prints
# "AssertionError: True is not false : <token>": the token is the whole tail of the line, after the
# runner's own frame. pytest frames `assert cond, token` the same way ("E       AssertionError: <token>").
class T(unittest.TestCase):
    def test_odd_rejected(self):
        self.assertTrue(is_even(4))
        self.assertFalse(is_even(3), "RECOMPUTE-KILL:" + os.environ.get("RECOMPUTE_KILL_NONCE", "") + ":odd-rejected")
unittest.main()
