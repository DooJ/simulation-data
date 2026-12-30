import csv
from decimal import Decimal
import json
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.parse import urlencode
ROOT = Path(__file__).resolve().parents[1]
URL = 'https://suisan-navi.pref.miyagi.jp/mizuage_top'
HEADER = ['市場', '魚種', '漁業種', '年', '月', '旬', '水揚量（キロ）']
PORTS = {'15230': '塩釜', '15231': '気仙沼', '15234': '石巻', '15233': '女川',
         '15232': '南三陸', '15236': '閖上', '15237': '亘理', '15241': '牡鹿', '15243': '七ヶ浜'}
EXCLUDED = {'8000': '養殖', '8100': 'のり養殖', '9996': '搬入･陸送', '9998': '輸入魚'}
SPECIES = '1290299'
CSV_LABEL = 'ブリ累計'
SHIOGAMA = {'マル市（塩釜）', '機船漁協（塩釜）', 'みなと塩釜'}
