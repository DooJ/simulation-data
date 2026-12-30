"""A collection run may only update complete JSON payloads, never source or raw inputs."""
import json
from pathlib import Path
import re
import sys

for line in sys.stdin:
    name = line.rstrip('\n')
    if not re.fullmatch(r'public/(index|(earthquake|weather|fish)/latest|weather/history/\d{4}-(0[1-9]|1[0-2]))\.json', name):
        raise SystemExit('Unexpected publish path')
    path = Path(name)
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size < 25*1024**2:
        raise SystemExit('Invalid publish file')
    payload = json.loads(path.read_bytes())
    if not isinstance(payload, dict) or not payload:
        raise SystemExit('Expected non-empty object')
    json.dumps(payload, allow_nan=False)
    print(name, path.stat().st_size)
