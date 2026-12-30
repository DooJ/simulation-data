import csv
from decimal import Decimal
import io
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import urlencode
import zipfile
ROOT = Path(__file__).resolve().parents[1]
BASE = "https://kosis.kr"
URL = BASE + "/statisticsList/mass/mass_list.jsp?org_id=101&srh_prd=M&tbl_id=DT_1EW0004"
ANNUAL_URL = URL.replace("srh_prd=M", "srh_prd=Y")

def filename(year, period="M"):
    return f"101_DT_1EW0004_{period}_{year}"
REGIONS = {
    "kr-west": ["23", "31", "34", "35"],
    "kr-south": ["21", "36", "38"],
    "kr-east": ["26", "32", "37"],
    "kr-jeju": ["39"],
}
CODES = sorted(code for ids in REGIONS.values() for code in ids)
BREAM = "110048"
YELLOWTAIL_GROUP = "110078"
SPECIES = {BREAM: "감성돔", YELLOWTAIL_GROUP: "방어류", "110": "어류"}

def aggregate(cells, ym, fish):
    # 2026-07 onward contains two levels for the same Jeonnam output. Keep
    # the old leaf code (36) after checking the combined code (12) is identical.
    if "12" in cells:
        if ym < "2026-07" or cells["12"] != cells["36"]:
            raise ValueError(f"{ym}: check new area grouping")
    total = cells["00"]
    values = {key: cells[key] for key in CODES if key in cells}
    residual = total - sum(values.values())
    if abs(residual) > Decimal("0.0001" if fish == BREAM else "0.0002"):
        raise ValueError(f"{ym}: national sum disagrees with regional reports by {residual} t")
    by_region = {}
    for region, codes in REGIONS.items():
        observed = [values[c] for c in codes if c in values]
        by_region[region] = float(sum(observed)) if observed else None
    by_code = {c: float(values[c]) if c in values else None for c in CODES}
    return float(total), by_code, by_region, float(residual)
