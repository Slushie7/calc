"""Entry point: ``python -m calc`` starts the calculator; ``python -m calc --test`` runs the tests."""

import os
import sys

# "python -m" puts the current directory first on the module search path, so a statistics.py or
# colorama.py in whatever folder the calculator was started from would be imported instead of the
# real one. The calc package itself is already loaded by now, so the entry can go. ("python -P"
# leaves it out to begin with; a PYTHONPATH entry for the same folder is kept.)
if not sys.flags.safe_path and sys.path and sys.path[0] == os.getcwd():
    del sys.path[0]

from .app import main  # after the search path is fixed

if __name__ == '__main__':
    raise SystemExit(main())
