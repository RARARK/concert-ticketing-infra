import sys
from pathlib import Path

# app/ 를 import 경로에 넣는다 (패키지: ticketing)
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app"))
