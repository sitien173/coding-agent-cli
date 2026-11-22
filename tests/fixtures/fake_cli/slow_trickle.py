"""Emit output on alternating pipes, then exit."""

import sys
import time

sys.stderr.write("stderr-activity\n")
sys.stderr.flush()
time.sleep(0.4)
sys.stdout.write("stdout-activity\n")
sys.stdout.flush()
time.sleep(0.4)
sys.stderr.write("stderr-activity\n")
sys.stderr.flush()
time.sleep(0.4)
sys.stdout.write("stdout-activity\n")
sys.stdout.flush()
