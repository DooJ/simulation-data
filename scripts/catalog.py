"""Write a deterministic, small index for checking publication dates without downloading the grids."""
from datetime import date
import json
from pathlib import Path

base = Path(__file__).resolve().parents[1] / 'public'
catalog = {'schema': 1, 'datasets': {}}
for source in ('weather', 'fish', 'earthquake'):
    path = base / source / 'latest.json'
    data = json.loads(path.read_bytes())
    day = data['day'] if source=='fish' else data['asOf']
    entry = dict(path=path.relative_to(base).as_posix(), day=date.fromisoformat(day).isoformat(),
                 bytes=path.stat().st_size)
    if source=='fish':
        entry.update(partial=data['status']['incomplete'])
    elif source=='weather':
        entry.update(cities=len(data['cities']), observationsThrough=min(
            max(days, default='') for days in data['stations'].values()))
    else:
        entry.update(krThrough=data['krThrough'], jpThrough=data['jpThrough'], gnssThrough=data['gnssByCountry'])
    catalog['datasets'][source] = entry

encoded = json.dumps(catalog, indent=2, allow_nan=False) + '\n'
(base/'index.json').write_text(encoded)
print(encoded)
