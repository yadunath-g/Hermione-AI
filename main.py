"""Compatibility launcher, so `python3 main.py` keeps working.

The application lives in hermione/app.py. When imported (as the tests do),
`main` is that very module, so patching main.X patches the application.
"""
import sys

if __name__ == "__main__":
    from hermione.cli import run

    sys.exit(run())
else:
    from hermione import app

    sys.modules[__name__] = app
