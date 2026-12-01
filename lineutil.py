"""Normalisation of OSM route labels into a single line name per line.

Handles the shapes OSM actually stores:
  "MTR Tsuen Wan Line (南行 Southbound)"            -> "Tsuen Wan Line"
  "Osaka Metro中央線 (夢洲 => 長田)"                  -> "Chūō Line"  (via name:en)
  "地铁 3号线：天河客运站 → 海傍"                       -> "Line 3"
  "Chengdu Metro Line 7: Inner Loop"                -> "Line 7"
  "Metro Line 11: Outer Circle"                     -> "Line 11"
  "Dalian Metro Line 3 (Jiuli Branch): Northbound"  -> "Line 3 (Jiuli Branch)"
"""
import re

CJK = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]")
DIRECTIONAL = re.compile(r"(=>|⇒|→|←|-->|->|–|—|\bto\b|\bdirection\b|\bbound\b|\bvia\b|↺|↻)")

CITY_WORDS = [
    "beijing", "shanghai", "guangzhou", "shenzhen", "tianjin", "chongqing", "chengdu", "wuhan",
    "nanjing", "hangzhou", "suzhou", "xi'an", "xian", "zhengzhou", "changsha", "shenyang", "harbin",
    "dalian", "qingdao", "jinan", "fuzhou", "xiamen", "kunming", "nanning", "guiyang", "lanzhou",
    "urumqi", "hefei", "changchun", "changzhou", "dongguan", "foshan", "ningbo", "wuxi", "nanchang",
]
PREFIX = re.compile(
    r"(?i)^(" + "|".join(CITY_WORDS) + r")\s+(?:metro|subway|rail transit|railway|轨道交通|地铁)\s*"
)
CITY_TAIL = re.compile(r"(?i)\s*,?\s*(" + "|".join(CITY_WORDS) + r")(?:\s+(?:metro|subway))?\s*$")
BARE = re.compile(r"(?i)^(?:subway|metro|underground|u-bahn|métro|metropolitana|t-bane|railway|"
                  r"light rail|rapid transit|urban rail)\s+")
NUM_CJK = re.compile(r"(\d{1,3})\s*号\s*线")
LINE_NUM = re.compile(r"(?i)\bline\s*(\d{1,3}[a-z]?)\b")


LIGNE = re.compile(r"(?i)^\s*(?:ligne|m[eé]tro)\s*(\d{1,3}[a-z]?|[A-Z])\b")
LINIE_U = re.compile(r"(?i)^\s*linie\s*(U\d{1,2}[a-z]?)\b")
LINHA = re.compile(r"(?i)^\s*linha\s*(\d{1,3}[a-z]?)\b")
LINIE = re.compile(r"(?i)^\s*linie\s*(\d{1,3}[a-z]?)\b")
LINEA = re.compile(r"(?i)^\s*l[ií]nea\s*(\d{1,3}[a-z]?)\b")


def from_cjk(s):
    m = NUM_CJK.search(s)
    if m:
        return f"Line {m.group(1)}"
    m = LINE_NUM.search(s)
    if m:
        return f"Line {m.group(1).upper()}"
    return ""


def from_local(s):
    """'Ligne 8 : Pointe du Lac → Balard' -> 'Line 8' (fr/es/pt/de)."""
    for rx in (LIGNE, LINHA, LINIE, LINEA):
        m = rx.match(s)
        if m:
            return f"Line {m.group(1).upper()}"
    m = LINIE_U.match(s)
    if m:
        return m.group(1).upper()
    return ""


def _strip_annotations(s):
    s = re.sub(r"(?i)\s*\((?:inner|outer)\s+(?:loop|circle|ring)\)\s*$", "", s)
    s = re.sub(r"(?i)\s*[:：]\s*(?:inner|outer)\s+(?:loop|circle|ring)\s*$", "", s)
    s = re.sub(r"(?i)\s*[:：]\s*(?:inner|outer)\s*$", "", s)
    return s


def _drop_direction(s):
    # trailing parenthetical that is a direction/terminus: "X (A => B)"
    s = re.sub(r"\s*\(([^()]*)\)\s*$",
               lambda m: "" if (DIRECTIONAL.search(m.group(1)) or re.search(
                   r"(?i)north ?bound|south ?bound|east ?bound|west ?bound|inbound|outbound|"
                   r"northbound|southbound|eastbound|westbound|peak|direction", m.group(1))) else m.group(0), s)
    # trailing ": direction" clause
    m = re.match(r"^(?P<head>.*?)\s*[:：]\s*(?P<tail>.+)$", s)
    if m and re.search(r"(?i)(northbound|southbound|eastbound|westbound)", m.group("tail")):
        head = m.group("head").strip()
        if head:
            return head
    if m and DIRECTIONAL.search(m.group("tail")):
        head = m.group("head").strip()
        if head:
            return head
    if DIRECTIONAL.search(s):
        head = DIRECTIONAL.split(s)[0].strip(" -–—:(")
        if head and re.search(r"(?i)(line|号线|ligne|linie)", head):
            return head
    return s


def line_label(raw, en=""):
    raw = (raw or "").strip()
    en = (en or "").strip()
    if en and not CJK.search(en):
        s = en
    elif raw and not CJK.search(raw):
        s = raw
    else:
        s = from_cjk(raw) or raw
    if not s:
        return ""
    if CJK.search(s):
        return from_cjk(s)
    loc = from_local(s)
    if loc:
        return loc

    s = _strip_annotations(s)
    s = from_local(_drop_direction(s)) or s
    s = PREFIX.sub("", s)
    s = CITY_TAIL.sub("", s)
    s = _drop_direction(s)
    s = re.sub(r"(?i)\s*\((?:m|metro|subway|u|s)\)\s*$", "", s)
    s = re.sub(r"(?i)^(?:osaka|tokyo|nagoya|kyoto|kobe|sapporo|fukuoka|yokohama|sendai|hiroshima|"
               r"saitama|chiba|kawasaki)\s+(?:city\s+)?(?:municipal\s+subway|subway|metro)\s*", "", s)
    s = BARE.sub("", s)
    s = re.sub(r"(?i)\s*,?\s*(?:rail transit|metro|subway|light rail)\s*$", "", s)
    m = re.match(r"^(?P<b>.*?)\s*\((?:jiuli|shuangliu|north|south|east|west)\s+branch\)\s*$", s)
    if m:
        s = f"{m.group('b')} Branch"

    m = re.match(r"^(?P<base>.*?\bLine\s*\d{1,3}[A-Za-z]?)\s*\((?P<note>[^)]*)\)\s*$", s)
    if m:
        note = m.group("note")
        note = re.sub(r"(?i)\b(changsha|chengdu|guangzhou|wuhan|nanjing|hangzhou|fuzhou|hefei|"
                      r"xiamen|suzhou|zhengzhou|dalian|qingdao|jinan|nanning|kunming|guiyang|"
                      r"shenyang|changchun|harbin|tianjin|xi'?an|changzhou|dongguan|foshan)\s+metro\b",
                      "", note, flags=re.I).strip(" ,")
        s = f"{m.group('base')} ({note})" if note and not DIRECTIONAL.search(note) else m.group("base")

    s = re.sub(r"\s+", " ", s).strip(" -–—:,")
    if re.fullmatch(r"\d{1,3}[A-Za-z]?", s):
        s = f"Line {s}"
    m = re.fullmatch(r"(?i)line\s*(\d{1,3}[A-Za-z]?)", s)
    if m:
        s = f"Line {m.group(1)}"
    if CJK.search(s):
        return from_cjk(s)
    return s


def normalise_line(s):
    return line_label(s)
