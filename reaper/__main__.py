"""Enable ``python -m reaper scan`` / ``python -m reaper reap <flag>``."""
import sys
from reaper.cli import main

if __name__ == "__main__":
    sys.exit(main())
