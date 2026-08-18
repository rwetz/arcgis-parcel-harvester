"""Single source of truth for the package version.

Kept in its own module so ``client`` can read it without importing the package
root, which would be circular.
"""

__version__ = "1.0.0"
