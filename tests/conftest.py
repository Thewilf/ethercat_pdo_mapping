import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

ESI_DIR = os.path.join(ROOT, "examples", "esi")
GATEWAY = os.path.join(ESI_DIR, "gateway_simple.xml")
SERVO = os.path.join(ESI_DIR, "servo_cia402.xml")
