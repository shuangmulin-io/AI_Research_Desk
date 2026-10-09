# AI Research Desk backend package
import sys
from pathlib import Path

# Add backend directory to sys.path so 'app...' imports work from anywhere
BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
