"""`python -m corroborate`, which is how the launcher starts the app."""

import sys

from corroborate.cli import main

if __name__ == "__main__":
    sys.exit(main())
