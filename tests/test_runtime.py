"""Check the binary used by the TCP integration suite."""

import os
import unittest
from pathlib import Path


class RuntimePresence(unittest.TestCase):
    def test_c_server_is_built_for_real_integration(self):
        executable = Path(os.environ.get("APP_SERVER", "build/testing-server"))
        self.assertTrue(executable.is_file(), "Run make all to build the C server")


if __name__ == "__main__":
    unittest.main()
