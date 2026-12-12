"""A linha de comando do robô: python -m app <comando>. Os comandos estão em app/comandos.py."""

import sys

from app.comandos import main

if __name__ == "__main__":
    sys.exit(main())
