"""Run the project from a checkout without installing the package."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent / "src"))

from supply_chain_copilot.cli import main

if __name__ == "__main__":
    main()
