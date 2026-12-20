"""球员名汉化：懂球帝标准译名库 + 音节音译（参考懂球帝 / 新华社标准）。

解析优先级：
1. 队内精准对照（data/players_dqd.json + 运行期缓存 data/cache/dqd_players.json）
2. 人工特例与全局懂球帝库对照（五大联赛一线队优先）
3. 懂球帝风格 Unicode 规范化音译（只取姓氏，处理冠词与复姓，不截断中文字符）

仅用于展示与上下文生成，不参与赔率/特征匹配。
"""

from __future__ import annotations

import concurrent.futures
import html
import json
import re
import threading
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

from . import config as cfg
from .names import TEAM_CN

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_WOMEN_OR_BASKET_RE = re.compile(r"(女足|女队|女篮|男篮|女|basketball)", re.I)
_PARTICLES = frozenset({
    "da", "de", "del", "della", "di", "do", "dos", "das", "du",
    "el", "la", "le", "lo", "van", "von", "ter", "ten", "den", "der", "al",
})

# 少量缩写/昵称/特殊历史球员兜底；一线现役以 data/players_dqd.json 为准
PLAYER_CN: dict[str, str] = {
    "B. Saka": "萨卡",
    "D. Szoboszlai": "索博斯洛伊",
    "F. Kessie": "凯西",
    "F. Mendy": "费兰-门迪",
    "A. Fati": "法蒂",
    "A. Gudmundsson": "古德蒙德松",
    "A. Milik": "米利克",
    "G. Raspadori": "拉斯帕多里",
    "G. Scamacca": "斯卡马卡",
    "F. Valverde": "巴尔韦德",
    "H. Ekitike": "埃基蒂克",
    "H. Elliott": "埃利奥特",
    "J. Grealish": "格拉利什",
    "K. Yildiz": "伊尔迪兹",
    "K. Gaspar": "加斯帕尔",
    "J. Frimpong": "弗林蓬",
    "L. Spinazzola": "斯皮纳佐拉",
    "M. Locatelli": "洛卡特利",
    "M. Salisu": "萨利苏",
    "L. Koleosho": "科莱奥肖",
    "J. Panichelli": "帕尼切利",
    "J. Ekhator": "埃哈托尔",
    "A. Odriozola": "奥德里奥索拉",
    "A. Oroz": "奥罗斯",
    "D. Boloca": "博洛卡",
    "F. Parisi": "帕里西",
    "A. Marusic": "马鲁西奇",
    "A. Ilic": "伊利奇",
    "E. Skhiri": "斯希里",
    "F. Grillitsch": "格里利奇",
    "B. Chardonnet": "沙尔多内",
    "F. Leysen": "莱森",
    "F. Israel": "伊斯雷尔",
    "B. Okoh": "奥科",
    "A. Adorante": "阿多兰特",
    "A. Cacciamani": "卡恰马尼",
    "Juanmi": "胡安米",
}

# (canonical_team, normalized_name) -> 懂球帝标准名
_TEAM_OVERRIDES: dict[tuple[str, str], str] = {
    ("Alaves", "c benavidez"): "贝纳维德斯",
    ("Alaves", "yusi"): "优素福-恩里克斯",
    ("Alaves", "a gimenez"): "希门尼斯",
}

# API-Football 等外部队名 -> names.TEAM_CN 标准键
_TEAM_ALIASES: dict[str, str] = {
    "manchester united": "Man United", "man utd": "Man United",
    "manchester city": "Man City",
    "nottingham forest": "Nott'm Forest",
    "wolverhampton wanderers": "Wolves", "wolverhampton": "Wolves",
    "tottenham hotspur": "Tottenham",
    "newcastle united": "Newcastle",
    "west ham united": "West Ham",
    "west bromwich albion": "West Brom",
    "leeds united": "Leeds", "leicester city": "Leicester",
    "ipswich town": "Ipswich", "luton town": "Luton",
    "hull city": "Hull", "huddersfield town": "Huddersfield",
    "cardiff city": "Cardiff", "coventry city": "Coventry",
    "norwich city": "Norwich", "stoke city": "Stoke", "swansea city": "Swansea",
    "brighton & hove albion": "Brighton", "brighton and hove albion": "Brighton",
    "afc bournemouth": "Bournemouth",
    "eintracht frankfurt": "Ein Frankfurt",
    "borussia dortmund": "Dortmund",
    "borussia monchengladbach": "M'gladbach", "borussia mönchengladbach": "M'gladbach",
    "bayer leverkusen": "Leverkusen", "bayer 04 leverkusen": "Leverkusen",
    "fc koln": "FC Koln", "1. fc koln": "FC Koln", "fc köln": "FC Koln", "1. fc köln": "FC Koln",
    "sv elversberg": "Elversberg", "st. pauli": "St Pauli", "fc st. pauli": "St Pauli",
    "spvgg greuther furth": "Greuther Furth", "spvgg greuther fürth": "Greuther Furth",
    "hertha bsc": "Hertha", "hertha berlin": "Hertha",
    "fc nurnberg": "Nurnberg", "1. fc nurnberg": "Nurnberg",
    "1. fc heidenheim": "Heidenheim", "fc heidenheim": "Heidenheim",
    "vfb stuttgart": "Stuttgart", "vfl wolfsburg": "Wolfsburg", "vfl bochum": "Bochum",
    "fc augsburg": "Augsburg", "sc freiburg": "Freiburg",
    "fsv mainz 05": "Mainz", "1. fsv mainz 05": "Mainz",
    "hamburger sv": "Hamburg", "tsg hoffenheim": "Hoffenheim",
    "hannover 96": "Hannover", "sv darmstadt 98": "Darmstadt",
    "athletic club": "Ath Bilbao", "athletic bilbao": "Ath Bilbao",
    "atletico madrid": "Ath Madrid", "atlético madrid": "Ath Madrid",
    "real betis": "Betis", "celta vigo": "Celta", "rc celta": "Celta",
    "deportivo alaves": "Alaves", "deportivo alavés": "Alaves",
    "deportivo la coruna": "La Coruna", "deportivo la coruña": "La Coruna", "deportivo": "La Coruna",
    "rcd espanyol": "Espanol", "espanyol": "Espanol",
    "real oviedo": "Oviedo", "racing santander": "Santander",
    "real sociedad": "Sociedad",
    "sporting gijon": "Sp Gijon", "sporting gijón": "Sp Gijon",
    "rayo vallecano": "Vallecano", "real valladolid": "Valladolid", "real mallorca": "Mallorca",
    "as roma": "Roma", "ac milan": "Milan", "inter milan": "Inter", "internazionale": "Inter",
    "hellas verona": "Verona", "us sassuolo": "Sassuolo",
    "paris saint germain": "Paris SG", "paris saint-germain": "Paris SG", "psg": "Paris SG",
    "as monaco": "Monaco", "olympique marseille": "Marseille", "olympique lyonnais": "Lyon",
    "losc lille": "Lille", "ogc nice": "Nice", "rc lens": "Lens",
    "stade rennais": "Rennes", "stade brestois": "Brest", "stade de reims": "Reims",
    "rc strasbourg": "Strasbourg", "fc nantes": "Nantes",
    "as saint-etienne": "St Etienne", "saint etienne": "St Etienne", "st. etienne": "St Etienne",
}
for _k, _v in TEAM_CN.items():
    _TEAM_ALIASES[_k.lower()] = _k
    _TEAM_ALIASES[_v.lower()] = _k

# 特殊字符替换：保留关键音值并在 Unicode 归一化前处理
_CHAR_REPL_TRANSLIT = str.maketrans({
    "ø": "o", "Ø": "o", "æ": "ae", "Æ": "ae", "œ": "oe", "Œ": "oe",
    "ß": "ss", "ł": "l", "Ł": "l", "đ": "d", "Đ": "d", "ð": "d", "Ð": "d",
    "þ": "th", "Þ": "th", "ı": "i", "İ": "i", "ğ": "g", "Ğ": "g",
    "ş": "s", "Ş": "s", "ç": "s", "Ç": "s", "ñ": "ny", "Ñ": "ny",
    "'": "", "’": "", "`": "",
})
_CHAR_REPL_KEY = str.maketrans({
    "ø": "o", "Ø": "o", "æ": "ae", "Æ": "ae", "œ": "oe", "Œ": "oe",
    "ß": "ss", "ł": "l", "Ł": "l", "đ": "d", "Đ": "d", "ð": "d", "Ð": "d",
    "þ": "th", "Þ": "th", "ı": "i", "İ": "i", "ğ": "g", "Ğ": "g",
    "ş": "s", "Ş": "s", "ç": "c", "Ç": "c",
    "'": "", "’": "", "`": "", "-": " ", ".": " ",
})

_SPECIAL_SURNAMES: dict[str, str] = {
    "gimenez": "希门尼斯", "jimenez": "希门尼斯", "benavidez": "贝纳维德斯",
    "martinez": "马丁内斯", "rodriguez": "罗德里格斯", "fernandez": "费尔南德斯",
    "hernandez": "埃尔南德斯", "gonzalez": "冈萨雷斯", "sanchez": "桑切斯",
    "ramirez": "拉米雷斯", "gomez": "戈麦斯", "lopez": "洛佩斯", "perez": "佩雷斯",
    "garcia": "加西亚", "silva": "席尔瓦", "santos": "桑托斯", "oliveira": "奥利韦拉",
    "pereira": "佩雷拉", "ferreira": "费雷拉", "costa": "科斯塔", "souza": "索萨",
    "palmer": "帕尔默", "james": "詹姆斯", "williams": "威廉斯", "barnett": "巴尼特",
    "smith": "史密斯", "jones": "琼斯", "taylor": "泰勒", "brown": "布朗",
    "wilson": "威尔逊", "johnson": "约翰逊", "davies": "戴维斯", "robinson": "罗宾逊",
    "wright": "赖特", "thompson": "汤普森", "evans": "埃文斯", "walker": "沃克",
    "white": "怀特", "roberts": "罗伯茨", "green": "格林", "hall": "霍尔",
    "wood": "伍德", "jackson": "杰克逊", "clarke": "克拉克", "harris": "哈里斯",
    "lewis": "刘易斯", "martin": "马丁", "king": "金", "baker": "贝克",
    "kelly": "凯利", "murphy": "墨菲", "oshea": "奥谢", "onien": "奥尼安",
    "oreilly": "奥赖利", "kaiser": "凯泽", "muller": "穆勒", "mueller": "穆勒",
    "meyer": "迈尔", "schmidt": "施密特", "schneider": "施奈德", "fischer": "菲舍尔",
    "weber": "韦伯", "wagner": "瓦格纳", "becker": "贝克尔", "hoffmann": "霍夫曼",
    "rossi": "罗西", "russo": "鲁索", "ferrari": "费拉里", "esposito": "埃斯波西托",
    "bianchi": "比安基", "romano": "罗马诺", "colombo": "科隆博", "ricci": "里奇",
    "marino": "马里诺", "greco": "格雷科", "bruno": "布鲁诺", "gallo": "加洛",
    "conti": "孔蒂", "mancini": "曼奇尼", "giordano": "焦尔达诺", "moretti": "莫雷蒂",
    "barbieri": "巴尔比耶里", "fontana": "丰塔纳", "dembele": "登贝莱", "fofana": "福法纳",
    "traore": "特拉奥雷", "diallo": "迪亚洛", "konate": "科纳特", "toure": "图雷",
    "camara": "卡马拉", "keita": "凯塔", "diarra": "迪亚拉", "coulibaly": "库利巴利",
    "sissoko": "西索科", "kone": "科内", "sarr": "萨尔", "mendy": "门迪",
    "bamba": "班巴", "ndiaye": "恩迪亚耶", "gueye": "盖伊", "niang": "尼昂",
    "sangare": "桑加雷", "petrovic": "彼得罗维奇", "milinkovic": "米林科维奇",
    "jovic": "约维奇", "kovacic": "科瓦契奇", "modric": "莫德里奇", "rakitic": "拉基蒂奇",
    "maksimovic": "马克西莫维奇", "pavlovic": "帕夫洛维奇",
}

_SYL: dict[str, str] = {
    "a": "阿", "e": "埃", "i": "伊", "o": "奥", "u": "乌", "y": "伊",
    "ai": "艾", "ao": "奥", "au": "奥", "aw": "奥", "ay": "艾",
    "ea": "伊", "ee": "伊", "ei": "艾", "eu": "欧", "ew": "尤", "ey": "埃",
    "ia": "亚", "ie": "耶", "io": "奥", "iu": "尤",
    "oa": "奥", "oe": "厄", "oi": "瓦", "oo": "乌", "ou": "乌", "ow": "奥", "oy": "奥伊",
    "ua": "瓦", "ue": "韦", "ui": "维", "uo": "沃", "uy": "伊",
    "iao": "姚", "eau": "奥",
    "ba": "巴", "be": "贝", "bi": "比", "bo": "博", "bu": "布", "by": "比",
    "ca": "卡", "ce": "塞", "ci": "奇", "co": "科", "cu": "库", "cy": "西",
    "cha": "查", "che": "切", "chi": "奇", "cho": "乔", "chu": "丘", "chy": "奇",
    "da": "达", "de": "德", "di": "迪", "do": "多", "du": "杜", "dy": "迪",
    "fa": "法", "fe": "费", "fi": "菲", "fo": "福", "fu": "富", "fy": "菲",
    "ga": "加", "ge": "格", "gi": "吉", "go": "戈", "gu": "古", "gy": "吉",
    "gha": "加", "ghe": "格", "ghi": "吉", "gho": "戈", "ghu": "古",
    "gia": "贾", "gie": "杰", "gio": "焦", "giu": "朱",
    "gna": "尼亚", "gne": "涅", "gni": "尼", "gno": "尼奥", "gnu": "纽",
    "ha": "哈", "he": "赫", "hi": "希", "ho": "霍", "hu": "胡", "hy": "希",
    "ja": "雅", "je": "耶", "ji": "吉", "jo": "约", "ju": "朱", "jy": "吉",
    "ka": "卡", "ke": "凯", "ki": "基", "ko": "科", "ku": "库", "ky": "基",
    "kha": "哈", "khe": "赫", "khi": "希", "kho": "霍", "khu": "胡",
    "la": "拉", "le": "莱", "li": "利", "lo": "洛", "lu": "卢", "ly": "利",
    "lla": "利亚", "lle": "列", "lli": "利", "llo": "略", "llu": "柳",
    "ma": "马", "me": "梅", "mi": "米", "mo": "莫", "mu": "穆", "my": "米",
    "na": "纳", "ne": "内", "ni": "尼", "no": "诺", "nu": "努", "ny": "尼",
    "nya": "尼亚", "nye": "涅", "nyi": "尼", "nyo": "尼奥",
    "pa": "帕", "pe": "佩", "pi": "皮", "po": "波", "pu": "普", "py": "皮",
    "pha": "法", "phe": "费", "phi": "菲", "pho": "福", "phu": "富",
    "qua": "夸", "que": "克", "qui": "基", "quo": "科",
    "ra": "拉", "re": "雷", "ri": "里", "ro": "罗", "ru": "鲁", "ry": "里",
    "rha": "拉", "rhe": "雷", "rhi": "里", "rho": "罗",
    "sa": "萨", "se": "塞", "si": "西", "so": "索", "su": "苏", "sy": "西",
    "scha": "沙", "sche": "舍", "schi": "希", "scho": "肖", "schu": "舒",
    "sha": "沙", "she": "谢", "shi": "希", "sho": "肖", "shu": "舒", "shy": "希",
    "ta": "塔", "te": "特", "ti": "蒂", "to": "托", "tu": "图", "ty": "蒂",
    "tha": "塔", "the": "特", "thi": "蒂", "tho": "托", "thu": "图",
    "tsa": "察", "tse": "策", "tsi": "齐", "tso": "措", "tsu": "茨",
    "va": "瓦", "ve": "韦", "vi": "维", "vo": "沃", "vu": "武", "vy": "维",
    "wa": "瓦", "we": "韦", "wi": "维", "wo": "沃", "wu": "伍", "wy": "威",
    "xa": "萨", "xe": "塞", "xi": "西", "xo": "索", "xu": "苏",
    "ya": "亚", "ye": "耶", "yi": "伊", "yo": "约", "yu": "尤",
    "za": "扎", "ze": "泽", "zi": "齐", "zo": "佐", "zu": "祖", "zy": "济",
    "zha": "扎", "zhe": "热", "zhi": "日", "zho": "若", "zhu": "朱",
    "bla": "布拉", "ble": "布莱", "bli": "布利", "blo": "布洛", "blu": "布鲁",
    "bra": "布拉", "bre": "布雷", "bri": "布里", "bro": "布罗", "bru": "布鲁",
    "cla": "克拉", "cle": "克莱", "cli": "克利", "clo": "克洛", "clu": "克鲁",
    "cra": "克拉", "cre": "克雷", "cri": "克里", "cro": "克罗", "cru": "克鲁",
    "dra": "德拉", "dre": "德雷", "dri": "德里", "dro": "德罗", "dru": "德鲁",
    "fla": "弗拉", "fle": "弗莱", "fli": "弗利", "flo": "弗洛", "flu": "弗鲁",
    "fra": "弗拉", "fre": "弗雷", "fri": "弗里", "fro": "弗罗", "fru": "弗鲁",
    "gla": "格拉", "gle": "格莱", "gli": "利", "glo": "格洛", "glu": "格鲁",
    "gra": "格拉", "gre": "格雷", "gri": "格里", "gro": "格罗", "gru": "格鲁",
    "pla": "普拉", "ple": "普莱", "pli": "普利", "plo": "普洛", "plu": "普鲁",
    "pra": "普拉", "pre": "普雷", "pri": "普里", "pro": "普罗", "pru": "普鲁",
    "sca": "斯卡", "sce": "谢", "sci": "希", "sco": "斯科", "scu": "斯库",
    "sla": "斯拉", "sle": "斯莱", "sli": "斯利", "slo": "斯洛", "slu": "斯卢",
    "sma": "斯马", "sme": "斯梅", "smi": "斯米", "smo": "斯莫", "smu": "斯穆",
    "sna": "斯纳", "sne": "斯内", "sni": "斯尼", "sno": "斯诺", "snu": "斯努",
    "spa": "斯帕", "spe": "斯佩", "spi": "斯皮", "spo": "斯波", "spu": "斯普",
    "sta": "斯塔", "ste": "斯特", "sti": "斯蒂", "sto": "斯托", "stu": "斯图",
    "stra": "斯特拉", "stre": "斯特雷", "stri": "斯特里", "stro": "斯特罗", "stru": "斯特鲁",
    "swa": "斯瓦", "swe": "斯韦", "swi": "斯威",
    "tra": "特拉", "tre": "特雷", "tri": "特里", "tro": "特罗", "tru": "特鲁",
    "vla": "弗拉", "vle": "弗莱", "vli": "弗利", "vlo": "弗洛",
}

# 辅音音节闭音节（仅后接辅音时触发，例如 Longstaff -> 朗斯塔夫）
_NASAL_MID: dict[str, str] = {
    "long": "朗", "lang": "朗", "ling": "林", "ring": "林", "king": "金",
    "cal": "卡尔", "mar": "马尔", "bar": "巴尔", "kar": "卡尔", "car": "卡尔",
    "ben": "本", "ken": "肯", "den": "登", "fen": "芬", "hen": "亨", "jen": "詹",
    "len": "伦", "men": "门", "pen": "彭", "ren": "伦", "sen": "森", "ten": "滕",
    "van": "范", "dan": "丹", "man": "曼", "pan": "潘", "san": "桑",
    "bon": "邦", "con": "孔", "don": "唐", "fon": "丰", "gon": "贡", "mon": "蒙", "ron": "龙",
}

_CODA: dict[str, str] = {
    "sson": "松", "sten": "斯滕", "stin": "斯廷", "ston": "斯顿",
    "ford": "福德", "field": "菲尔德", "wood": "伍德", "well": "韦尔",
    "berg": "贝格", "burg": "堡", "mann": "曼", "man": "曼", "ham": "姆",
    "son": "森", "sen": "森", "san": "桑", "sin": "辛", "ton": "顿", "don": "顿", "tin": "廷",
    "long": "朗", "lang": "朗", "ling": "林", "ring": "林", "sing": "辛", "king": "金",
    "ang": "昂", "eng": "恩", "ing": "因", "ong": "翁", "ung": "翁",
    "ght": "特", "sch": "什", "tcz": "茨",
    "ez": "斯", "es": "斯", "os": "斯", "as": "斯", "is": "斯", "us": "斯", "ys": "斯",
    "mer": "默", "ner": "纳", "ker": "克", "ler": "勒", "ter": "特", "ver": "弗", "zer": "泽", "ser": "瑟",
    "er": "尔", "el": "尔", "ar": "尔", "ir": "尔", "ur": "尔", "or": "尔",
    "ble": "布尔", "ple": "普尔", "tle": "特尔", "dle": "德尔", "gle": "格尔", "kle": "克尔", "cle": "克尔",
    "on": "翁", "an": "安", "in": "因", "en": "恩", "un": "温", "yn": "因",
    "am": "姆", "em": "姆", "im": "姆", "om": "姆", "um": "姆",
    "vic": "维奇", "vich": "维奇", "cic": "契奇", "tic": "蒂奇",
    "nic": "尼奇", "lic": "利奇", "ric": "里奇",
    "ik": "克", "ic": "奇", "ek": "克", "ak": "克", "ok": "克", "uk": "克", "ck": "克",
    "ov": "奥夫", "ev": "耶夫", "av": "阿夫",
    "ch": "奇", "sh": "什", "th": "斯", "tz": "茨", "ng": "恩",
    "ley": "利", "ney": "尼", "by": "比", "dy": "迪", "ty": "蒂", "ky": "基", "ny": "尼", "ry": "里",
    "i": "伊", "o": "奥", "a": "阿", "e": "埃", "y": "伊", "u": "乌",
    "s": "斯", "n": "恩", "m": "姆", "l": "尔", "r": "尔", "t": "特",
    "k": "克", "d": "德", "f": "夫", "p": "普", "g": "格", "b": "布",
    "z": "兹", "v": "夫", "x": "克斯",
}

_KEYS = sorted(_SYL, key=len, reverse=True)
_NASAL_KEYS = sorted(_NASAL_MID, key=len, reverse=True)
_CODA_KEYS = sorted(_CODA, key=len, reverse=True)
_CONSONANT = {
    "b": "布", "c": "克", "d": "德", "f": "夫", "g": "格", "h": "赫",
    "j": "吉", "k": "克", "l": "尔", "m": "姆", "n": "恩", "p": "普",
    "q": "克", "r": "尔", "s": "斯", "t": "特", "v": "夫", "w": "瓦",
    "x": "克斯", "z": "兹",
}

_LOCK = threading.RLock()
_INDEX: dict | None = None
_NEG_CACHE: set[tuple[str, str | None]] = set()


def _fix_text(s: str) -> str:
    s = html.unescape(str(s or "")).strip()
    if any(ch in s for ch in ("Ã", "Ä", "Å", "Æ", "È", "É", "Ð", "Ñ", "Þ", "å", "æ")):
        try:
            s2 = s.encode("latin1").decode("utf-8")
            if s2 != s:
                s = s2
        except Exception:
            pass
    return s


def _fold(s: str, table: dict[int, str]) -> str:
    s = _fix_text(s).translate(table)
    s = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in s if not unicodedata.combining(ch))


def _norm_str(s: str) -> str:
    return re.sub(r"\s+", " ", _fold(s, _CHAR_REPL_KEY).lower()).strip()


def _norm_team(team: str | None) -> str | None:
    if not team:
        return None
    s = re.sub(r"(U\d\d|二队|B队|预备队|青年队)$", "", str(team).strip())
    s = re.sub(r"\s+", " ", s.strip().lower())
    return _TEAM_ALIASES.get(s, team)


def _extract_keys(en_name: str) -> tuple[list[str], list[str], list[str], list[str]]:
    n = _norm_str(en_name)
    words = [w for w in n.split(" ") if w]
    if not words:
        return [], [], [], []
    exact = [n]
    fl: list[str] = []
    inits: list[str] = []
    if len(words) >= 2:
        fl.append(f"{words[0]} {words[-1]}")
        if len(words) >= 3:
            fl.extend([
                f"{words[0]} {words[1]}",
                " ".join(words[1:]),
                " ".join(words[:-1]),
                f"{' '.join(words[1:])} {words[0]}",
            ])
        else:
            fl.append(f"{words[1]} {words[0]}")
        inits.extend([
            f"{words[0][0]} {' '.join(words[1:])}",
            f"{words[0][0]} {''.join(words[1:])}",
            f"{words[0][0]} {words[-1]}",
        ])
        if len(words) >= 3:
            inits.extend([f"{words[0][0]} {words[1]}", f"{words[1][0]} {words[0]}"])
        non_p = [w for w in words[1:] if w not in _PARTICLES]
        if non_p:
            inits.extend([f"{words[0][0]} {' '.join(non_p)}", f"{words[0]} {' '.join(non_p)}"])
    return exact, fl, inits, words


def _build_bucket(items: list[tuple[str, str]]) -> dict:
    b: dict = {
        "exact": {}, "fl": {}, "init": {},
        "last": {}, "last_cnt": {},
        "first": {}, "first_cnt": {},
        "full_words": [],
    }
    for en_n, cn_n in items:
        if not cn_n or not _CJK_RE.search(cn_n):
            continue
        exact, fl, inits, words = _extract_keys(en_n)
        if not words:
            continue
        for k in exact:
            b["exact"].setdefault(k, cn_n)
        for k in fl:
            b["fl"].setdefault(k, cn_n)
        for k in inits:
            b["init"].setdefault(k, cn_n)
        lw, fw = words[-1], words[0]
        if len(lw) >= 3:
            b["last_cnt"][lw] = b["last_cnt"].get(lw, 0) + 1
            b["last"].setdefault(lw, cn_n)
        if len(fw) >= 3:
            b["first_cnt"][fw] = b["first_cnt"].get(fw, 0) + 1
            b["first"].setdefault(fw, cn_n)
        b["full_words"].append((words, cn_n))
    for w, cnt in b["last_cnt"].items():
        if cnt > 1:
            b["last"].pop(w, None)
    for w, cnt in b["first_cnt"].items():
        if cnt > 1:
            b["first"].pop(w, None)
    return b


def _dqd_paths() -> tuple[Path, Path]:
    return (
        cfg.ROOT / "data" / "players_dqd.json",
        cfg.ROOT / "data" / "cache" / "dqd_players.json",
    )


def _load_index() -> dict:
    static_path, cache_path = _dqd_paths()
    teams_raw: dict[str, list[tuple[str, str]]] = {}
    extra_raw: list[tuple[str, str, str]] = []
    if static_path.exists():
        try:
            d = json.loads(static_path.read_text(encoding="utf-8"))
            for t, pls in (d.get("teams") or {}).items():
                teams_raw[t] = [(x[0], x[1]) for x in pls if len(x) >= 2]
            for rec in d.get("extra") or []:
                if len(rec) >= 2:
                    extra_raw.append((rec[0], rec[1], rec[2] if len(rec) >= 3 else ""))
        except Exception:
            pass
    if cache_path.exists():
        try:
            d = json.loads(cache_path.read_text(encoding="utf-8"))
            for rec in d.get("extra") or []:
                if len(rec) >= 2:
                    extra_raw.append((rec[0], rec[1], rec[2] if len(rec) >= 3 else ""))
        except Exception:
            pass

    for en_n, cn_n, t_raw in extra_raw:
        t_canon = _norm_team(t_raw)
        if t_canon:
            teams_raw.setdefault(t_canon, []).append((en_n, cn_n))

    team_buckets = {t: _build_bucket(pls) for t, pls in teams_raw.items()}
    all_items: list[tuple[str, str]] = []
    for pls in teams_raw.values():
        all_items.extend(pls)
    for en_n, cn_n, _ in extra_raw:
        all_items.append((en_n, cn_n))
    for k, v in PLAYER_CN.items():
        all_items.append((k, v))
    global_bucket = _build_bucket(all_items)
    return {"team": team_buckets, "global": global_bucket}


def _get_index() -> dict:
    global _INDEX
    with _LOCK:
        if _INDEX is None:
            _INDEX = _load_index()
        return _INDEX


def _lookup_dqd(name: str, team: str | None = None) -> str | None:
    normed = _norm_str(name)
    if not normed:
        return None
    tkey = _norm_team(team)
    if tkey and (tkey, normed) in _TEAM_OVERRIDES:
        return _TEAM_OVERRIDES[(tkey, normed)]

    exact, fl, inits, words = _extract_keys(name)
    if not words:
        return None
    idx = _get_index()
    buckets = []
    if tkey and tkey in idx["team"]:
        buckets.append((True, idx["team"][tkey]))
    buckets.append((False, idx["global"]))

    for is_team, b in buckets:
        for k in exact:
            if k in b["exact"]:
                return b["exact"][k]
        for k in fl:
            if k in b["exact"]:
                return b["exact"][k]
            if k in b["fl"]:
                return b["fl"][k]
        for k in inits:
            if k in b["init"]:
                return b["init"][k]
        if is_team:
            if len(words) >= 2 and len(words[-1]) >= 4:
                matches = [
                    cn for ew, cn in b["full_words"]
                    if ew[0] == words[0] and ew[-1].startswith(words[-1])
                ]
                if len(matches) == 1:
                    return matches[0]
            if words[-1] in b["last"]:
                return b["last"][words[-1]]
            if len(words) == 1 and words[0] in b["first"]:
                return b["first"][words[0]]
            if len(words) >= 2 and len(words[0]) >= 5 and words[0] in b["exact"]:
                return b["exact"][words[0]]

    if len(words) == 1 and words[0] in idx["global"]["last"]:
        return idx["global"]["last"][words[0]]
    return None


def _translit_word(word: str) -> str:
    w = "".join(ch for ch in word.lower() if ch.isalpha())
    if not w:
        return ""
    if w in _SPECIAL_SURNAMES:
        return _SPECIAL_SURNAMES[w]
    w = re.sub(r"([bdfghjkmnpqrstvwxz])\1+", r"\1", w)
    w = re.sub(r"l{3,}", "l", w)
    w = re.sub(r"ll(?![aeiouy])", "l", w)
    out: list[str] = []
    i, n = 0, len(w)
    while i < n:
        rem = n - i
        if rem <= 6:
            matched_coda = False
            for k in _CODA_KEYS:
                if rem == len(k) and w.endswith(k, i):
                    out.append(_CODA[k])
                    i = n
                    matched_coda = True
                    break
            if matched_coda:
                break
        # 辅音前闭音节（Longstaff -> 朗+斯塔夫，Hojlund 的 j 前不成音节由下面跳过）
        matched_nasal = False
        for nk in _NASAL_KEYS:
            kl = len(nk)
            if w.startswith(nk, i) and i + kl < n and w[i + kl] not in "aeiouy":
                out.append(_NASAL_MID[nk])
                i += kl
                matched_nasal = True
                break
        if matched_nasal:
            continue
        if w[i] == "j" and i > 0 and (i + 1 >= n or w[i + 1] not in "aeiouy"):
            out.append("伊")
            i += 1
            continue
        for k in _KEYS:
            if w.startswith(k, i):
                out.append(_SYL[k])
                i += len(k)
                break
        else:
            if w[i] in _CONSONANT:
                out.append(_CONSONANT[w[i]])
            i += 1
    return "".join(out)


def _translit(name: str) -> str:
    s = _fold(name, _CHAR_REPL_TRANSLIT)
    tokens = [t for t in re.split(r"\s+", s) if t]
    if not tokens:
        return ""
    if len(tokens) == 1:
        parts = [p for p in tokens[0].split("-") if p]
        t_parts = [_translit_word(p) for p in parts]
        return "-".join(x for x in t_parts if x)

    lows = [t.lower().strip(".") for t in tokens]
    if len(tokens) >= 4 and lows[-3] in _PARTICLES and lows[-2] in _PARTICLES:
        chosen = tokens[-3:]
    elif len(tokens) >= 3 and lows[-2] in _PARTICLES:
        chosen = tokens[-2:]
    elif len(tokens) >= 2 and lows[-1] in _PARTICLES:
        chosen = tokens[-2:]
    else:
        chosen = [tokens[-1]]

    out_parts: list[str] = []
    for tok in chosen:
        subs = [p for p in tok.split("-") if p]
        t_subs = [x for x in (_translit_word(p) for p in subs) if x]
        if t_subs:
            out_parts.append("-".join(t_subs))
    if len(chosen) > 1 and chosen[0].lower().strip(".") in _PARTICLES:
        return "".join(out_parts)
    return "-".join(out_parts)


def cn_player(name: str, team: str | None = None) -> str:
    """将英文球员名转为懂球帝风格中文译名（未入库时按姓氏音译）。"""
    if not name:
        return ""
    raw = str(name).strip()
    hit = _lookup_dqd(raw, team)
    if hit:
        return hit
    if raw in PLAYER_CN:
        return PLAYER_CN[raw]
    t = _translit(raw)
    return t or _fix_text(raw)


def prefetch_players(pairs: list[tuple[str, str | None]], timeout: float = 2.0) -> int:
    """为尚未入库的新秀/临时召回球员按需批量查询懂球帝译名并写入本地缓存。"""
    todo: list[tuple[str, str | None]] = []
    with _LOCK:
        for name, team in pairs:
            if not name:
                continue
            key = (_norm_str(name), _norm_team(team))
            if not key[0] or key in _NEG_CACHE:
                continue
            if _lookup_dqd(name, team) or name.strip() in PLAYER_CN:
                continue
            if (name, _norm_team(team)) not in todo:
                todo.append((name, _norm_team(team)))
    if not todo:
        return 0

    headers = {"User-Agent": "Mozilla/5.0"}

    def _search(item: tuple[str, str | None]):
        raw_name, t_canon = item
        words = _norm_str(raw_name).split(" ")
        if not words:
            return item, None
        is_init = len(words) > 1 and len(words[0]) <= 2
        kw = " ".join(words[1:]) if is_init else _fold(raw_name, _CHAR_REPL_TRANSLIT)
        url = f"https://api.dongqiudi.com/search?keywords={urllib.parse.quote(kw)}&type=player"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
                d = json.loads(r.read().decode("utf-8"))
        except Exception:
            return item, None
        t_cn = TEAM_CN.get(t_canon or "", "")
        q_init, q_last = words[0][0], words[-1]
        best = None
        best_sc = 0
        for p in d.get("players") or []:
            if p.get("type") != "player":
                continue
            cn_n = re.sub(r"<[^>]+>", "", p.get("person_name") or "").strip()
            en_n = re.sub(r"<[^>]+>", "", p.get("person_en_name") or "").strip()
            pt = (p.get("team") or "").strip()
            if not cn_n or not en_n or not _CJK_RE.search(cn_n) or _WOMEN_OR_BASKET_RE.search(pt):
                continue
            pw = _norm_str(en_n).split(" ")
            if not pw:
                continue
            sc = 0
            if _norm_str(en_n) == _norm_str(raw_name) and len(words) >= 2:
                sc = 100
            elif not is_init and len(words) >= 2 and pw[0] == words[0] and pw[-1] == q_last:
                sc = 85
            elif t_cn and t_cn in pt and is_init and pw[0].startswith(q_init) and q_last in pw:
                sc = 95
            elif t_cn and t_cn in pt and len(words) == 1 and words[0] in pw:
                sc = 80
            if sc > best_sc:
                best_sc = sc
                best = [en_n, cn_n, t_canon or ""]
        return item, best

    found: list[list[str]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(todo))) as ex:
        for item, res in ex.map(_search, todo):
            if res:
                found.append(res)
            else:
                with _LOCK:
                    _NEG_CACHE.add((_norm_str(item[0]), item[1]))

    if not found:
        return 0
    _, cache_path = _dqd_paths()
    with _LOCK:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        existing: list[list[str]] = []
        if cache_path.exists():
            try:
                existing = json.loads(cache_path.read_text(encoding="utf-8")).get("extra") or []
            except Exception:
                existing = []
        seen = {(x[0], x[1], x[2] if len(x) >= 3 else "") for x in existing}
        added = 0
        for rec in found:
            key = (rec[0], rec[1], rec[2])
            if key not in seen:
                existing.append(rec)
                seen.add(key)
                added += 1
        if added:
            cache_path.write_text(
                json.dumps({"extra": existing}, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8",
            )
            global _INDEX
            _INDEX = None
        return added
