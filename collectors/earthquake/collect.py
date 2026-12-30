"""Update KMA/JMA events and NGL displacements. Never execute downloaded data."""
import argparse
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import html
import json
import math
from pathlib import Path
import re
from statistics import median
import subprocess
from urllib.parse import urlencode

if __package__:
    from .coasts import LandMask
else:
    from coasts import LandMask

HERE = Path(__file__).resolve().parent
DATA = HERE.parents[1] / "public" / "earthquake"
LATEST = DATA / "latest.json"
BASELINE = {
    "history-gnss.json": "795eb40154185f073160d2bd5742f9394bdb26f042f1128979a5b4f389fffe87",
    "history-jp.json": "a0a5dd0a38772bd181a48c8b953d1dad0e1e25123bbdfb64fabc7012eb9446ad",
    "history-kr.json": "650450a3945646e31bc035031ad7fef59824513985cc688d253185834d86c14c",
    "history-near.json": "4276ba6bbbb906ca1c363030025b89e72555ed4ceb26a4f9e055d5abf4b82e59"
}
DAY = timedelta(days=1)
KST = timezone(timedelta(hours=9))
START = date(2026, 1, 1)
PERIODS = (7, 14, 30)
EPOCH = date(1970, 1, 1)
KMA = "https://www.weather.go.kr/w/earthquake-volcano/search/korea.do"
JMA = "https://www.data.jma.go.jp/eqev/data/daily_map"
NGL = "https://geodesy.unr.edu/gps_timeseries/IGS20"


def fetch(url):
    return subprocess.check_output([
        "curl", "-q", "--proto", "=https", "-fsSL", "--retry", "2",
        "--connect-timeout", "10", "--max-time", "40", "--max-filesize", "16000000", url,
    ])


def midnight(day):
    return (day - EPOCH).days * 86400 - 32400


def parse_catalog(body, start, end):
    # 기상청 엑셀 내려받기는 xls 확장자와 달리 UTF-8 HTML 표이다.
    content = body.decode("utf-8")
    table = re.search(r"<tbody[^>]*>(.*?)</tbody>", content, re.S)
    if not table:
        raise ValueError("지진 목록 표 없음")
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", table[1], re.S)
    if not rows or len(rows) >= 4000:
        raise ValueError(f"{start}~{end} 목록이 비었거나 4천 건 한도에 도달함. 기간 분할 필요")
    events = []
    for index, row in enumerate(rows):
        cells = [html.unescape(re.sub("<[^>]+>", "", value)).strip()
                 for value in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(cells) != 10 or int(cells[0]) != len(rows) - index:
            raise ValueError(f"{start} 목록 {index + 1}행 순번 또는 열 확인 필요")
        _, stamp, mag, depth, _, lat, lon, place, _, _ = cells
        when = datetime.strptime(stamp, "%Y/%m/%d %H:%M:%S").replace(tzinfo=KST)
        if (lat, lon) == ("-", "-"):
            latitude, longitude = None, None
        elif lat.endswith(" N") and lon.endswith(" E"):
            latitude, longitude = float(lat[:-2]), float(lon[:-2])
            if not (30 <= latitude <= 45 and 120 <= longitude <= 135):
                raise ValueError(f"국내 좌표 범위 확인 필요 {cells[:8]}")
        else:
            raise ValueError(f"좌표 표기 확인 필요 {cells[:8]}")
        magnitude = float(mag)
        km = None if depth in ("", "-") else float(depth)
        if not (start <= when.date() <= end
                and -3 <= magnitude <= 10 and (km is None or 0 <= km <= 800) and place):
            raise ValueError(f"관측값 확인 필요 {cells[:8]}")
        events.append([int(when.timestamp()), latitude, longitude, magnitude, km, place])
    return events


DAILY_ROW = re.compile(
    r"^(\d{4})\s+(\d+)\s+(\d+)\s+(\d+):(\d+)\s+(\d+\.\d+)\s+"
    r"(\d+)°\s*(\d+\.\d+)'N\s+(\d+)°\s*(\d+\.\d+)'E\s+(\S+)\s+(\S+)\s*"
)


def daily_record(line, day):
    match = DAILY_ROW.match(line)
    if not match:
        raise ValueError(f"잠정치 형식 오류 {line}")
    y, mo, d, h, mi, sec, lat, lat_min, lon, lon_min, depth, m = match.groups()
    if day != date(int(y), int(mo), int(d)):
        raise ValueError(f"{day} 자료의 일자 불일치 {line}")
    if not (int(h) < 24 and int(mi) < 60 and float(sec) < 60 and int(lat) <= 90 and int(lon) <= 180
            and float(lat_min) < 60 and float(lon_min) < 60 and (depth == "-" or 0 <= int(depth) <= 800)
            and (m == "-" or -5 <= float(m) <= 10)):
        raise ValueError(f"{day} 잠정치 숫자 확인 필요 {line}")
    if m == "-" or float(m) < 3:
        return None
    stamp = midnight(day) + int(h) * 3600 + int(mi) * 60 + int(float(sec))
    return [stamp, round(int(lat) + float(lat_min)/60, 5), round(int(lon) + float(lon_min)/60, 5),
            float(m), None if depth == "-" else int(depth)]


def daily_lines(body, path):
    match = re.search(r"<pre>(.*?)</pre>", body.decode("utf-8"), re.S)
    if not match:
        raise ValueError(f"{path}에 온전한 진원 목록이 없습니다.")
    lines = [s.strip() for s in match[1].splitlines() if s.strip() and s.lstrip()[0].isdigit()]
    if not lines:
        raise ValueError(f"{path}에 자료가 없습니다.")
    return lines


def movements(points):
    """세 날짜가 모두 존재하는 구간의 좌표 중앙값으로 이동을 계산한다."""
    smoothed = {
        day: tuple(median(points[day - offset][axis] for offset in range(3))
                   for axis in (0, 1))
        for day in sorted(points) if day - 1 in points and day - 2 in points
    }
    rows = []
    for day, current in smoothed.items():
        values = []
        for length in PERIODS:
            previous = smoothed.get(day - length)
            if previous is None:
                values.extend((None, None))
            else:
                values.extend(round((x - y) * 1000, 1) for x, y in zip(current, previous))
        if any(value is not None for value in values):
            rows.append([day * 86400, *values])
    return rows


def positions(body, site, through):
    code = site["id"]
    lines = body.decode("ascii").splitlines()
    if not lines or lines[0].split()[8:11] != ["__east(m)", "____n0(m)", "_north(m)"]:
        raise ValueError(f"{code} unexpected tenv3 header")
    points = {}
    origin = None
    for line in lines[1:]:
        r = line.split()
        if len(r) != 23 or r[0] != code:
            raise ValueError(f"{code} invalid tenv3 row")
        day = int(r[3]) - 40587
        if day > (through - EPOCH).days or day < (START - EPOCH).days - 32:
            continue
        if not (0 < float(r[14]) <= .01 and 0 < float(r[15]) <= .01):
            continue
        lat, lon = float(r[20]), float(r[21]) % 360
        meridian = float(r[6])
        if origin is None:
            origin = meridian
        east, north = float(r[7])+float(r[8]), float(r[9])+float(r[10])
        if (meridian != origin or not (abs(lat-site["lat"]) < .001 and abs(lon-site["lon"]) < .001)
                or not math.isfinite(east) or not math.isfinite(north)):
            raise ValueError(f"{code} reference or coordinate changed")
        points[day] = (east, north)
    return origin, points


def update_gnss(site, through):
    code = site["id"]
    # Fill the delayed final solutions with rapid solutions where available.
    kinds = ["tenv3"] if re.fullmatch("J[0-9]{3}", code) else ["rapids", "tenv3"]
    points = {}
    origin = None
    last = site["rows"][-1][0] // 86400
    for kind in kinds:
        ref, data = positions(fetch(f"{NGL}/{kind}/IGS20/{code}.tenv3"), site, through)
        if not data:
            continue
        if origin is not None and ref != origin:
            raise ValueError(f"{code} reference meridian mismatch")
        origin = ref
        points.update(data)
        if min(points) <= last - 31:
            break
    rows = [row for row in movements(points) if row[0] > last * 86400]
    site["rows"].extend(rows)
    print(f"NGL {code} +{len(rows)}", flush=True)


def gnss_dates(sites):
    return {country: str(EPOCH + DAY * (max(s["rows"][-1][0] for s in sites
                                            if s["country"] == country) // 86400))
            for country in ("kr", "jp")}


def refresh(pkg, as_of):
    kr_end, jp_end = as_of - DAY, as_of - 2 * DAY
    old_kr = date.fromisoformat(pkg["krThrough"])
    old_jp = date.fromisoformat(pkg["jpThrough"])
    if old_kr > kr_end or old_jp > jp_end:
        raise ValueError("Cannot move observation windows backwards")
    if kr_end > old_kr:
        # Re-read the active year to pick up corrections and late reports.
        first = date(old_kr.year, 1, 1)
        rows = [r for r in pkg["kr"] if r[0] < midnight(first)]
        for year in range(first.year, kr_end.year + 1):
            start = date(year, 1, 1)
            end = min(date(year, 12, 31), kr_end)
            begin = date(year-1, 12, 1) if end.month == 1 else start
            query = urlencode(dict(startTm=begin, endTm=end, startSize="", dpType="a", xls=1))
            batch = parse_catalog(fetch(f"{KMA}?{query}"), begin, end)
            if any(r[1] is None for r in batch):
                raise ValueError("New KMA rows with missing coordinates require review")
            rows.extend(r for r in batch if r[0] >= midnight(start))
        if len(rows) < len(pkg["kr"]) or max(r[0] for r in rows) < pkg["kr"][-1][0]:
            raise ValueError("KMA count decreased. Check the annual catalogue")
        pkg["kr"] = sorted(rows, key=lambda row: row[0])
        print(f"KMA through {kr_end}", flush=True)
    if jp_end > old_jp:
        mask = LandMask(HERE / "coasts.json")
        for i in range((jp_end - old_jp).days):
            day = old_jp + (i+1)*DAY
            body = fetch(f"{JMA}/{day:%Y%m%d}.html")
            for line in daily_lines(body, day):
                row = daily_record(line, day)
                if row is None:
                    continue
                _, lat, lon, mag, _ = row
                if 22 <= lat <= 49 and 122 <= lon <= 153:
                    pkg["jp"].append(row)
                if mag >= 5 and mask.accepts(lat, lon):
                    pkg["near"].append(row)
            print(f"JMA {day}", flush=True)
        for key in ("jp", "near"):
            pkg[key].sort(key=lambda r: r[0])
    failures = 0
    for site in pkg["gnss"]:
        try:
            update_gnss(site, kr_end)
            failures = 0
        except (subprocess.CalledProcessError, ValueError) as exc:
            print(f"::warning::NGL {site['id']} retained previous observation ({type(exc).__name__})")
            failures += 1
            if failures == 3:
                print("::warning::NGL temporarily unavailable. Retaining remaining GNSS observations")
                break
    pkg.update(asOf=str(as_of), krThrough=str(kr_end), jpThrough=str(jp_end),
               gnssByCountry=gnss_dates(pkg["gnss"]), counts=counts(pkg))


def counts(pkg):
    return dict(kr=len(pkg["kr"]), jp=len(pkg["jp"]), near=len(pkg["near"]),
                gnss=sum(len(s["rows"]) for s in pkg["gnss"]))


def validate(pkg):
    as_of = date.fromisoformat(pkg["asOf"])
    if (pkg["counts"] != counts(pkg) or pkg["schema"] != 1 or pkg["start"] != str(START)
            or not date(2026, 12, 28) <= as_of <= datetime.now(KST).date()
            or pkg["krThrough"] != str(as_of - DAY) or pkg["jpThrough"] != str(as_of - 2*DAY)
            or pkg["missingCoordinates"] != 23):
        raise ValueError("Wrong release, dates or schema")
    for key, threshold, south, north, west, east, minimum in (
            ("kr", -3, 30, 45, 120, 135, 1145), ("jp", 3, 22, 49, 122, 153, 6306),
            ("near", 5, 18, 49, 119, 158, 139)):
        records = pkg[key]
        until = midnight(as_of if key == "kr" else as_of - DAY)
        if len(records) < minimum or len(set(map(tuple, records))) != len(records):
            raise ValueError(f"Truncated or duplicated {key} catalogue")
        previous = midnight(START)
        for row in records:
            stamp, lat, lon, mag, depth = row[:5]
            if not (len(row) == (6 if key == "kr" else 5) and type(stamp) is int
                    and previous <= stamp < until and south <= lat <= north and west <= lon <= east
                    and threshold <= mag <= 10 and (depth is None or 0 <= depth <= 800)):
                raise ValueError(f"Bad {key} record")
            if key == "kr" and (not 0 < len(row[5]) <= 200 or re.search(r"[<>\x00-\x1f]", row[5])):
                raise ValueError("Invalid location")
            previous = stamp
    sites = pkg["gnss"]
    if len(sites) != 40 or len({s["id"] for s in sites}) != len(sites):
        raise ValueError("Missing or duplicate GNSS stations")
    for s in sites:
        if not (re.fullmatch("[A-Z0-9]{4}", s["id"]) and s["country"] in ("kr", "jp")
                and 26 < s["lat"] < 46 and 125 < s["lon"] < 146 and s["rows"]):
            raise ValueError("Invalid station")
        previous = (START - EPOCH).days * 86400 - 1
        for row in s["rows"]:
            if not (len(row) == 7 and type(row[0]) is int and row[0] % 86400 == 0
                    and previous < row[0] < (as_of - EPOCH).days * 86400
                    and any(v is not None for v in row[1:])
                    and all((row[i] is None) == (row[i+1] is None) for i in (1, 3, 5))
                    and all(v is None or abs(v) < 100000 for v in row[1:])):
                raise ValueError("Invalid GNSS displacement")
            previous = row[0]
    if gnss_dates(sites) != pkg["gnssByCountry"]:
        raise ValueError("Incorrect GNSS dates")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Validate committed data without network access")
    args = parser.parse_args()
    for name, expected in BASELINE.items():
        if sha256((DATA / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Unexpected changes in {name}")
    pkg = json.loads(LATEST.read_bytes())
    validate(pkg)
    if not args.check:
        refresh(pkg, datetime.now(KST).date())
        validate(pkg)
        encoded = json.dumps(pkg, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
        if len(encoded.encode()) > 24 * 1024**2:
            raise ValueError("Rotate snapshot before publishing")
        tmp = LATEST.with_suffix(".tmp")
        tmp.write_text(encoded, encoding="utf-8")
        tmp.replace(LATEST)
    print(pkg["asOf"], {k: len(pkg[k]) for k in ("kr", "jp", "near", "gnss")}, pkg["gnssByCountry"])


if __name__ == "__main__":
    main()
