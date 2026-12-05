"""
Title and artist normalization and cleaning for music matching.
"""

import difflib
import re
import unicodedata
from dataclasses import dataclass, field
from typing import List, Tuple, Optional, Set

# Patterns commonly appended to song titles on NetEase / QQ Music / Spotify
NOISE_PATTERNS = [
    r"\(live[^\)]*\)",
    r"\[live[^\]]*\]",
    r"\(现场[^\)]*\)",
    r"\[现场[^\]]*\]",
    r"\(伴奏[^\)]*\)",
    r"\[伴奏[^\]]*\]",
    r"\(instrumental[^\)]*\)",
    r"\[instrumental[^\]]*\]",
    r"\(remix[^\)]*\)",
    r"\[remix[^\]]*\]",
    r"\(feat[^\)]*\)",
    r"\[feat[^\]]*\]",
    r"\(ft\.[^\)]*\)",
    r"\(acoustic[^\)]*\)",
    r"\[acoustic[^\]]*\]",
    r"\(piano[^\)]*\)",
    r"\[piano[^\]]*\]",
    r"\(guitar[^\)]*\)",
    r"\[guitar[^\]]*\]",
    r"\(radio edit[^\)]*\)",
    r"\(deluxe[^\)]*\)",
    r"\(bonus track[^\)]*\)",
    r"\(remastered?[^\)]*\)",
    r"\[remastered?[^\)]*\)",
    r"\(20\d\d remastered?[^\)]*\)",
    r"\(19\d\d remastered?[^\)]*\)",
    r"\(version[^\)]*\)",
    r"【[^】]*】",
    r"（[^）]*）",
]


VERSION_MAP = {
    "live": ["live", "现场", "现场版", "演唱会", "live version", "live at"],
    "remix": ["remix", "混音", "club mix", "extended mix", "dj版"],
    "instrumental": ["instrumental", "伴奏", "伴奏版", "纯伴奏", "karaoke", "卡拉ok", "off vocal"],
    "acoustic": ["acoustic", "不插电", "acoustic version", "acoustic ver", "acoustic ver."],
    "demo": ["demo", "小样", "试听版"],
    "cover": ["cover", "翻唱"],
    "remaster": ["remaster", "remastered", "重制", "重制版", "version"],
    "piano": ["piano", "钢琴", "钢琴版", "piano version", "piano ver", "piano ver."],
    "guitar": ["guitar", "吉他", "吉他版"],
    "orchestral": ["orchestral", "交响", "管弦乐", "symphonic", "orchestra", "orchestra ver", "orchestra ver."],
    "radio_edit": ["radio edit", "电台版"],
    "deluxe": ["deluxe", "bonus track", "豪华版"],
    "sped_up": ["sped up", "加速版"],
    "slowed": ["slowed", "慢速版", "slowed + reverb", "slowed and reverb"],
    "tv_size": ["tv size", "tv ver", "tv ver.", "tv version", "anime ver", "anime version", "tv edit"],
    "japanese_ver": [
        "japanese version", "japanese ver", "japanese ver.", "japan ver", "japan version",
        "jp ver", "jp ver.", "日语版", "日文版", "日本語ver", "日本語ver.", "日本語版",
    ],
    "english_ver": [
        "english version", "english ver", "english ver.", "eng ver", "eng version",
        "英语版", "英文版", "英語ver", "英語ver.", "英語版",
    ],
    "chinese_ver": [
        "chinese version", "chinese ver", "chinese ver.", "chn ver", "chn ver.",
        "中文版", "国语版", "普通话版", "華語版", "中国語ver", "中国語版",
    ],
    "korean_ver": [
        "korean version", "korean ver", "korean ver.", "kor ver", "kor ver.",
        "韩语版", "韩文版", "韓国語ver", "韓国語版",
    ],
    "alternate_cut": ["director's cut", "directors cut", "ディレクターズカット", "special cut", "alternate cut"],
}

LANGUAGE_VERSION_MAP = {
    "japanese": [
        "japanese ver", "japanese version", "japanese ver.", "japan ver", "japan version",
        "jp ver", "jp ver.", "日语版", "日文版", "日本語ver", "日本語ver.", "日本語版",
    ],
    "english": [
        "english ver", "english version", "english ver.", "eng ver", "eng version",
        "英语版", "英文版", "英語ver", "英語ver.", "英語版",
    ],
    "chinese": [
        "chinese ver", "chinese version", "chinese ver.", "chn ver", "chn ver.",
        "中文版", "国语版", "普通话版", "華語版", "中国語ver", "中国語版",
    ],
    "korean": [
        "korean ver", "korean version", "korean ver.", "kor ver", "kor ver.",
        "韩语版", "韩文版", "韓国語ver", "韓国語版",
    ],
}

ALL_VERSION_EXACT_TAGS: Set[str] = set()
for _kws in VERSION_MAP.values():
    for _kw in _kws:
        ALL_VERSION_EXACT_TAGS.add(_kw.lower().strip(" ."))
for _kws in LANGUAGE_VERSION_MAP.values():
    for _kw in _kws:
        ALL_VERSION_EXACT_TAGS.add(_kw.lower().strip(" ."))

VERSION_TOKEN_VOCAB = {
    "ver", "version", "live", "remix", "mix", "edit", "cut", "take",
    "session", "sessions", "acoustic", "instrumental", "inst", "piano",
    "guitar", "orchestral", "orchestra", "symphonic", "demo", "deluxe",
    "extended", "clean", "explicit", "bonus", "track", "karaoke", "dub",
    "unplugged", "radio", "club", "special", "edition", "remaster",
    "remastered", "sped", "up", "slowed", "reverb", "tv", "size", "anime",
    "japanese", "english", "chinese", "korean", "spanish", "french",
    "german", "cantonese", "mandarin", "jp", "eng", "chn", "kor",
    "&", "+", "and", "with", "in", "at", "of", "the", "part", "pt", "vol",
}

# Recognized music projects, game studios, community brands, and publisher entities
PROJECT_OR_PUBLISHER_ENTITIES = {
    "hoyofair", "hoyo-mix", "hoyomix", "riot games music", "project sekai",
    "monstercat", "a-sketch", "vocaloid", "san-z", "三z-studio", "三z工作室",
    "bandai namco", "square enix music", "capcom sound team", "sega sound team",
    "nintendo", "arcaea", "rayark", "bilibili", "netease cloud music", "qq music",
    "mihoyo", "hypergryph", "塞壬唱片", "monster siren records", "siren records",
}

NOISE_ARTISTS = {
    "群星", "various artists", "v.a.", "v.a", "未知", "未知歌手", "unknown",
    "unknown artist", "合唱", "原声带", "ost", "网络歌手", "佚名", "null"
}

SUBTITLE_PATTERN = r"\s*[-–—/]\s*(?:电视剧|电影|网剧|网综|综艺|动漫|动画|游戏|广播剧|舞台剧|话剧|纪录片|短剧|OST|主题曲|插曲|片尾曲|片头曲|宣传曲|推广曲|概念曲|角色曲|原声带|插曲|同人曲|纯享版|精选版|完整版|高品质|无损|官方版|动态歌词|剪辑版|影视原声).*"

WORK_SOURCE_PATTERN = (
    r"(?:《[^》]+》|〈[^〉]+〉|“[^”]+”|\"[^\"]+\")?\s*"
    r"(?:"
    r"(?:电视剧|网剧|电影|网络电影|动画|动漫|游戏|广播剧|舞台剧|话剧|纪录片|短剧|剧集|影集|戏剧|特摄)\s*《[^》]+》\s*(?:片头曲|片尾曲|主题曲|插曲|概念曲|宣传曲|推广曲|角色曲|印象曲|原声带|影视原声|电影原声|电视剧原声|ost)?"
    r"|(?:《[^》]+》|〈[^〉]+〉|“[^”]+”|\"[^\"]+\")\s*(?:电视剧|网剧|电影|网络电影|动画|动漫|游戏|广播剧|舞台剧|话剧|纪录片|短剧|剧集|影集|戏剧|特摄)?\s*(?:片头曲|片尾曲|主题曲|插曲|概念曲|宣传曲|推广曲|角色曲|印象曲|原声带|影视原声|电影原声|电视剧原声|ost)"
    r"|(?:(?:电视剧|网剧|电影|网络电影|动画|动漫|游戏)\s*(?:片头曲|片尾曲|主题曲|插曲|概念曲|宣传曲|推广曲|角色曲|印象曲|原声带|影视原声|电影原声|电视剧原声))"
    r"|(?:(?:^|\s)(?:影视原声|电影原声|电视剧原声|原声带)(?:\s|$))"
    r"|(?:(?:theme\s+song|insert\s+song|soundtrack|ost)\s+(?:from|for|of)\b)"
    r"|(?:from\s+[\"“'].+[\"”'])"
    r"|(?:^ost$)"
    r")"
)
WORK_SOURCE_REGEX = re.compile(WORK_SOURCE_PATTERN, re.IGNORECASE)


@dataclass
class ParsedTitleDetails:
    raw_title: str = ""
    core_title: str = ""
    title_variants: List[str] = field(default_factory=list)
    variant_details: List[Tuple[str, str, bool]] = field(default_factory=list)  # (text, provenance, is_speculative)
    version_tags: List[str] = field(default_factory=list)
    language_version: Optional[str] = None  # "japanese", "english", "chinese", "korean"
    title_credits: List[str] = field(default_factory=list)  # extracted from feat./ft./with in title
    work_source: Optional[str] = None  # OST / TV / Movie / Game / Drama work provenance annotation
    covered_entity: Optional[str] = None  # Original singer/entity in Cover (e.g. 乐正绫)


@dataclass
class ParsedArtistDetails:
    primary: str = ""
    featured: List[str] = field(default_factory=list)          # explicit feat. / ft. / featuring / with
    character_voices: List[str] = field(default_factory=list)  # CV: / voice:
    collaborators: List[str] = field(default_factory=list)     # & / + / / / 、 / ×
    aliases: List[str] = field(default_factory=list)           # readings / bracketed aliases
    all_names: List[str] = field(default_factory=list)         # all valid parsed names
    publisher_or_project: Optional[str] = None                 # recognized label / project brand
    title_credits: List[str] = field(default_factory=list)     # credits extracted from song title


class TextCleaner:
    """Provides methods for cleaning, parsing, and normalizing song metadata."""

    @staticmethod
    def kana_to_romaji(text: str) -> str:
        """Convert Japanese Hiragana and Katakana to lowercase Hepburn Romaji."""
        if not text:
            return ""
        kana_map = {
            # Digraphs & Combinations (2 chars)
            "きゃ": "kya", "きゅ": "kyu", "きょ": "kyo",
            "しゃ": "sha", "しゅ": "shu", "しょ": "sho",
            "ちゃ": "cha", "ちゅ": "chu", "ちょ": "cho",
            "にゃ": "nya", "にゅ": "nyu", "にょ": "nyo",
            "ひゃ": "hya", "ひゅ": "hyu", "ひょ": "hyo",
            "みゃ": "mya", "みゅ": "myu", "みょ": "myo",
            "りゃ": "rya", "りゅ": "ryu", "りょ": "ryo",
            "ぎゃ": "gya", "ぎゅ": "gyu", "ぎょ": "gyo",
            "じゃ": "ja", "じゅ": "ju", "じょ": "jo",
            "びゃ": "bya", "びゅ": "byu", "びょ": "byo",
            "ぴゃ": "pya", "ぴゅ": "pyu", "ぴょ": "pyo",
            "てぃ": "ti", "でぃ": "di", "ふぁ": "fa", "ふぃ": "fi",
            "ふぇ": "fe", "ふぉ": "fo", "うぃ": "wi", "うぇ": "we", "うぉ": "wo",
            "しぇ": "she", "じぇ": "je", "ちぇ": "che", "つぁ": "tsa", "でゅ": "dyu",

            # Monographs (1 char)
            "あ": "a", "い": "i", "う": "u", "え": "e", "お": "o",
            "か": "ka", "き": "ki", "く": "ku", "け": "ke", "こ": "ko",
            "さ": "sa", "し": "shi", "す": "su", "せ": "se", "そ": "so",
            "た": "ta", "ち": "chi", "つ": "tsu", "て": "te", "と": "to",
            "な": "na", "に": "ni", "ぬ": "nu", "ね": "ne", "の": "no",
            "は": "ha", "ひ": "hi", "ふ": "fu", "へ": "he", "ほ": "ho",
            "ま": "ma", "み": "mi", "む": "mu", "め": "me", "も": "mo",
            "や": "ya", "ゆ": "yu", "よ": "yo",
            "ら": "ra", "り": "ri", "る": "ru", "れ": "re", "ろ": "ro",
            "わ": "wa", "を": "o", "ん": "n",
            "が": "ga", "ぎ": "gi", "ぐ": "gu", "げ": "ge", "ご": "go",
            "ざ": "za", "じ": "ji", "ず": "zu", "ぜ": "ze", "ぞ": "zo",
            "だ": "da", "ぢ": "ji", "づ": "zu", "で": "de", "ど": "do",
            "ば": "ba", "び": "bi", "ぶ": "bu", "べ": "be", "ぼ": "bo",
            "ぱ": "pa", "ぴ": "pi", "ぷ": "pu", "ぺ": "pe", "ぽ": "po",
            "ゔ": "vu",
            "ぁ": "a", "ぃ": "i", "ぅ": "u", "ぇ": "e", "ぉ": "o", "ゎ": "wa",
        }
        hira = []
        for c in text:
            code = ord(c)
            if 0x30A1 <= code <= 0x30F6:
                hira.append(chr(code - 0x60))
            elif c in ("ー", "〜", "～"):
                continue
            elif c == "ヴ":
                hira.append("ゔ")
            else:
                hira.append(c)
        s = "".join(hira)

        out = []
        i = 0
        n = len(s)
        while i < n:
            if i + 1 < n and s[i:i+2] in kana_map:
                out.append(kana_map[s[i:i+2]])
                i += 2
            elif s[i] in kana_map:
                out.append(kana_map[s[i]])
                i += 1
            elif s[i] == "っ" and i + 1 < n:
                nxt = kana_map.get(s[i+1], "")
                if nxt:
                    out.append(nxt[0])
                i += 1
            else:
                out.append(s[i])
                i += 1
        return "".join(out)

    @staticmethod
    def japanese_to_romaji(text: str) -> str:
        """
        Convert Japanese text (Kanji + Kana) to lowercase Hepburn Romaji.
        Uses curated Kanji compound mappings first, then converts remaining Kana.
        """
        if not text:
            return ""
        from applemusic.matcher.title_aliases import KANJI_TO_ROMAJI_COMPOUNDS
        s = text
        for kanji, romaji in KANJI_TO_ROMAJI_COMPOUNDS:
            if kanji in s:
                s = s.replace(kanji, f" {romaji} ")

        romaji_s = TextCleaner.kana_to_romaji(s)
        romaji_s = re.sub(r"\s+", " ", romaji_s).strip().lower()
        return romaji_s

    @staticmethod
    def get_japanese_romaji_variants(text: str, is_artist: bool = False) -> List[str]:
        """
        Generate all plausible Romaji transliterations for Japanese text,
        accounting for Kana, morphological analysis (pykakasi), curated compounds,
        and On'yomi/Kun'yomi multi-readings for Kanji.
        """
        if not text:
            return []

        # Pure Hanzi guard: if text contains NO Kana ([\u3040-\u30ff]) and no curated compound,
        # do not run pykakasi or multi-readings. Returning empty list.
        has_kana = bool(re.search(r"[\u3040-\u30ff]", text))
        from applemusic.matcher.title_aliases import KANJI_TO_ROMAJI_COMPOUNDS
        has_compound = any(k in text for k, _ in KANJI_TO_ROMAJI_COMPOUNDS)

        if not has_kana and not has_compound:
            return []

        import itertools
        variants: dict = {}

        # 1. Base curated compound replacement + Kana conversion
        base = TextCleaner.japanese_to_romaji(text)
        if base:
            clean_b = re.sub(r"\s+", " ", base).strip().lower()
            if clean_b and not re.search(r"[\u4e00-\u9fa5]", clean_b):
                variants[clean_b] = None
                variants[re.sub(r"[^\w]", "", clean_b)] = None

        # 2. pykakasi conversion (if available)
        try:
            import pykakasi
            k = pykakasi.kakasi()
            res = k.convert(text)
            if res:
                # If any token containing CJK or word characters failed to convert,
                # do not drop it silently (which causes false substring matches like 別の歌手 -> 歌手).
                has_unconverted = any(
                    not item.get("hepburn") and re.search(r"[\u4e00-\u9fa5\u3040-\u30ff\w]", item.get("orig", ""))
                    for item in res
                )
                if not has_unconverted:
                    hep = " ".join(item.get("hepburn", "") for item in res if item.get("hepburn")).strip().lower()
                    if hep and not re.search(r"[\u4e00-\u9fa5]", hep):
                        clean_hep = re.sub(r"\s+", " ", hep).strip().lower()
                        variants[clean_hep] = None
                        variants[re.sub(r"[^\w]", "", clean_hep)] = None
        except Exception:
            pass

        # 3. On'yomi and Kun'yomi multi-reading combinations
        from applemusic.matcher.title_aliases import KANJI_MULTI_READINGS
        c_text = TextCleaner.clean_title(text)
        kanji_in_text = [ch for ch in c_text if ch in KANJI_MULTI_READINGS]
        if kanji_in_text and len(kanji_in_text) <= 4:
            slots = []
            for ch in c_text:
                if ch in KANJI_MULTI_READINGS:
                    slots.append(KANJI_MULTI_READINGS[ch])
                elif re.search(r"[\u3040-\u30ff]", ch):
                    slots.append([TextCleaner.kana_to_romaji(ch)])
                elif ch.isspace():
                    slots.append([" "])
                elif re.match(r"[a-zA-Z0-9]", ch):
                    slots.append([ch.lower()])
                else:
                    romaji_ch = TextCleaner.japanese_to_romaji(ch)
                    if romaji_ch and romaji_ch != ch.lower():
                        slots.append([romaji_ch])
                    else:
                        slots.append([ch.lower()])

            total_combos = 1
            for s in slots:
                total_combos *= len(s)
                if total_combos > 32:
                    break

            if total_combos <= 32:
                for combo in itertools.product(*slots):
                    raw = "".join(combo)
                    clean_v = re.sub(r"\s+", " ", raw).strip().lower()
                    clean_np = re.sub(r"[^\w]", "", raw).lower()
                    if clean_v and not re.search(r"[\u4e00-\u9fa5]", clean_v):
                        variants[clean_v] = None
                    if clean_np and not re.search(r"[\u4e00-\u9fa5]", clean_np):
                        variants[clean_np] = None


        # Add inverted order for multi-word Romaji (e.g. Last First vs First Last: fujita akane <-> akane fujita)
        # Only when is_artist=True (not for song titles)
        if is_artist:
            for v in list(variants.keys()):
                parts = v.split()
                if len(parts) == 2:
                    inv1 = f"{parts[1]} {parts[0]}"
                    inv2 = f"{parts[1]}{parts[0]}"
                    if inv1 not in variants:
                        variants[inv1] = None
                    if inv2 not in variants:
                        variants[inv2] = None

        return [v for v in variants.keys() if v]

    @staticmethod
    def phonetic_loanword_stem(s: str) -> str:
        """
        Normalize Katakana-derived Romaji or English/French loanword into a simplified phonetic stem.
        Examples:
          'miraaju' -> 'mirag'
          'mirage' -> 'mirag'
          'sparkle' -> 'sparkl'
        """
        if not s:
            return ""
        # Lowercase and keep letters
        s = re.sub(r"[^a-zA-Z]", "", s).lower()
        if not s:
            return ""

        # Collapse repeated vowels (aa -> a, ii -> i, uu -> u, ee -> e, oo -> o)
        s = re.sub(r"([aeiou])\1+", r"\1", s)

        # Common Katakana-Romaji loanword phonetic correspondences
        s = s.replace("ph", "f")
        s = re.sub(r"c([eiy])", r"s\1", s)
        s = s.replace("ck", "k").replace("c", "k").replace("q", "k")
        s = s.replace("v", "b")
        s = s.replace("l", "r")
        s = s.replace("th", "s")

        # Normalize soft g / French / English j:
        # e.g., mirage -> mirag, miraju -> mirag
        s = re.sub(r"(?:j[ui]|ge|dge|je)$", "g", s)
        s = re.sub(r"j[ui]", "g", s)

        # Drop Japanese epenthetic trailing vowels [uo] unless word is very short (<= 3)
        if len(s) > 3:
            s = re.sub(r"[uo]$", "", s)
            # Drop silent trailing 'e'
            s = re.sub(r"e$", "", s)

        return s

    @staticmethod
    def match_katakana_loanword(s1: str, s2: str) -> float:
        """
        Phonetically compare a Katakana title with an English/Romaji title.
        Returns similarity in [0.0, 1.0].
        """
        if not s1 or not s2:
            return 0.0

        has_kana_1 = bool(re.search(r"[\u30a0-\u30ff]", s1))
        has_kana_2 = bool(re.search(r"[\u30a0-\u30ff]", s2))
        if not (has_kana_1 or has_kana_2):
            return 0.0

        kana_str, latin_str = (s1, s2) if has_kana_1 else (s2, s1)
        # If latin_str contains CJK or Kana, this is not a pure Katakana <-> Latin loanword pair
        if re.search(r"[\u3040-\u30ff\u4e00-\u9fa5]", latin_str):
            return 0.0

        romaji_variants = TextCleaner.get_japanese_romaji_variants(kana_str)
        if not romaji_variants:
            romaji_variants = [TextCleaner.kana_to_romaji(kana_str)]

        latin_stem = TextCleaner.phonetic_loanword_stem(latin_str)
        if not latin_stem:
            return 0.0

        best_sim = 0.0
        for r in romaji_variants:
            r_stem = TextCleaner.phonetic_loanword_stem(r)
            if not r_stem:
                continue
            if r_stem == latin_stem:
                return 1.0
            ratio = difflib.SequenceMatcher(None, r_stem, latin_stem).ratio()
            if ratio > best_sim:
                best_sim = ratio

        return best_sim

    @classmethod
    def is_work_source(cls, text: str) -> bool:
        """
        Check if text represents an OST, television, film, anime, or video game work provenance annotation
        (e.g. 《古剑奇谭》电视剧片头曲, 电视剧原声带, 电影插曲, Theme Song from ...).
        """
        if not text:
            return False
        clean = text.strip()
        return bool(WORK_SOURCE_REGEX.search(clean))

    @staticmethod
    def split_title_segments(text: str) -> List[str]:
        """Split annotation separators, not punctuation inside literal titles."""
        return re.split(r"\s+[-/／]\s+|\s*[–—]\s*", text)

    @classmethod
    def is_version_or_context_note(cls, text: str) -> bool:
        """
        Determine if bracketed text or subtitle represents version information,
        performance venue/tour context, edition, credit, or work source explanation,
        rather than a genuine alternate/translated song title.

        Strict grammatical and structural rules:
        - Work source (OST, film, TV, anime, game provenance) -> True
        - Explicit credits/roles (Cover, feat., prod. by, etc.) -> True
        - Venue/Tour/Performance context (Live at <location>, Recorded at, ... Tour Live, etc.) -> True
        - Exact version phrase match (Live, Remix, Instrumental, Acoustic, Demo, etc.) -> True
        - Explicit version suffix (Guitar Ver., Acoustic Version, 2024 Remix, 吉他版, etc.) -> True
        - Language version / compound version (Japanese Ver. Live) -> True
        - Full song titles (The Show, The Festival, Live and Let Die, Guitar Song, etc.) -> False!
        """
        if not text:
            return True
        s = text.strip()
        if len(s) < 2:
            return True

        # 1. Work source (OST, film, TV, anime, game, drama)
        if cls.is_work_source(s):
            return True

        # 2. Explicit credit syntax; bare 'with'/'by' also begin ordinary titles.
        if re.search(
            r"^(?:cover|翻唱|feat\.?|ft\.?|featuring|prod\.?|produced\s+by|performed\s+by|原唱|翻自|作词|作曲|演唱|编曲|选自)\b",
            s,
            flags=re.IGNORECASE,
        ):
            return True

        s_lower = s.lower().strip()
        clean_tag = re.sub(r"^[^\w\u4e00-\u9fa5]+|[^\w\u4e00-\u9fa5]+$", "", s_lower)

        # 3. Explicit venue / recording / tour context grammar:
        # 3A. Prepositional venue/recording phrase: e.g. "Live at Wembley", "Recorded at Abbey Road"
        if re.search(
            r"^(?:live\s+(?:at|in|from)|recorded\s+(?:at|in|live)|unplugged\s+at)\b",
            s_lower,
        ):
            return True

        # 3B. Tour / Concert / Session suffix: e.g. "World Tour Live", "Eras Tour", "Tokyo Dome Concert"
        if re.search(
            r"\b(?:world\s+tour|tour(?:\s+live)?|concert(?:\s+live)?|in\s+concert|live\s+session|live\s+sessions)\b$",
            s_lower,
        ):
            return True

        # Chinese tour/concert/live suffixes: e.g. "巡回演唱会", "演唱会", "现场版", "现场录音", "音乐节现场"
        if re.search(
            r"(?:巡回|巡回演唱会|巡演|专场|演唱会|现场版|现场录音|实况|舞台版|剧场版|周年版)$",
            s_lower,
        ):
            return True
        if re.search(r"(?:音乐节|艺术节|演唱会|巡回)\s*(?:现场|实况|录音)", s_lower):
            return True

        # 4. Exact match with known version or language keywords: e.g. "Live", "Guitar", "Piano", "伴奏", "现场版"
        if clean_tag in ALL_VERSION_EXACT_TAGS:
            return True

        # 5. Explicit version suffix (head-modifier / role):
        # e.g. "Guitar Ver.", "Acoustic Version", "2024 Remix", "Club Mix", "Radio Edit", "Take 2", "吉他版"
        if re.search(
            r"\b(?:ver\.?|version|remix|mix|edit|cut|take\s*\d+|session|sessions|recording|dub|instrumental|inst|karaoke|acoustic|live|unplugged|orchestral)\b$",
            s_lower,
        ):
            parts = s_lower.split()
            if len(parts) >= 2 and parts[0] not in ("the", "a", "an", "this", "that"):
                return True

        # Chinese version suffix
        if re.search(
            r"(?:版|重置|重制|重录|演奏版|伴奏|伴奏带|纯享版|试听版|官方版|重唱版|现场|录音)$",
            s_lower,
        ):
            return True

        # 6. Compound version / language tags: all tokens belong to version vocabulary
        # e.g. "Japanese Ver. Live", "English Version Remix", "2024 Acoustic Live"
        raw_tokens = re.findall(r"[\w]+", s_lower)
        if len(raw_tokens) >= 2 and all(
            tok in VERSION_TOKEN_VOCAB or tok.isdigit() for tok in raw_tokens
        ):
            has_actual_vtag = any(
                tok in {"ver", "version", "live", "remix", "mix", "edit", "acoustic",
                        "instrumental", "inst", "piano", "guitar", "demo", "japanese",
                        "english", "chinese", "korean"}
                for tok in raw_tokens
            )
            if has_actual_vtag:
                return True

        return False

    @staticmethod
    def normalize(text: str) -> str:
        """Normalize unicode, convert full-width characters, strip spaces, convert Traditional to Simplified Chinese."""
        if not text:
            return ""
        text = unicodedata.normalize("NFKC", text)
        # Convert non-breaking space
        text = text.replace("\xa0", " ").replace("\u3000", " ")
        # Convert Traditional to Simplified Chinese
        from applemusic.matcher.zh_table import to_simplified
        text = to_simplified(text)
        # Lowercase
        text = text.lower().strip()
        return text

    @classmethod
    def extract_bilingual_segments(cls, core: str) -> List[str]:
        """
        Extract continuous bilingual translation segments (e.g. '不虚此行 On the Journey', 'ReDreaming Angel 复梦天使').
        Returns list of segment strings, or empty list.
        """
        if not core:
            return []
        s = core.strip()
        # Japanese Kana is not Chinese/English bilingual
        if re.search(r"[\u3040-\u30ff]", s):
            return []

        def is_valid_pair(cjk: str, lat: str) -> bool:
            # Must have >= 1 Chinese char and no Latin letters in CJK
            if len(re.findall(r"[\u4e00-\u9fa5]", cjk)) < 1 or re.search(r"[a-zA-Z]", cjk):
                return False
            # Must have >= 3 Latin letters and no Chinese chars in Latin
            if len(re.findall(r"[a-zA-Z]", lat)) < 3 or re.search(r"[\u4e00-\u9fa5]", lat):
                return False
            lat_words = [w for w in re.findall(r"[a-zA-Z]+", lat.lower())]
            if not lat_words:
                return False
            # Exclude single common version tags or format keywords
            single_noise = {
                "live", "remix", "instrumental", "acoustic", "demo", "ver", "version",
                "edit", "cut", "cover", "ost", "bgm", "piano", "guitar", "orchestral",
                "sped", "slowed", "op", "ed", "ep", "single", "album", "deluxe", "radio",
            }
            if len(lat_words) == 1 and lat_words[0] in single_noise:
                return False
            # Exclude short codes where all words are <= 2 letters (e.g. OP 1, ED 2)
            if all(len(w) <= 2 for w in lat_words):
                return False
            return True

        # Chinese + English
        m1 = re.match(r"^([\u4e00-\u9fa50-9\s·•]{1,})\s+([a-zA-Z0-9\s'’,\.\-!&]{3,})$", s)
        if m1:
            cjk, lat = m1.group(1).strip(), m1.group(2).strip()
            if is_valid_pair(cjk, lat):
                return [cjk, lat]

        # English + Chinese
        m2 = re.match(r"^([a-zA-Z0-9\s'’,\.\-!&]{3,})\s+([\u4e00-\u9fa50-9\s·•]{1,})$", s)
        if m2:
            lat, cjk = m2.group(1).strip(), m2.group(2).strip()
            if is_valid_pair(cjk, lat):
                return [cjk, lat]

        return []

    @classmethod
    def _parse_title_components(
        cls, title: str
    ) -> Tuple[str, List[str], Optional[str], List[str], Optional[str], Optional[str]]:
        """
        Internal full title parser.
        Returns (core_title, version_tags, language_version, title_credits, work_source, covered_entity).
        """
        if not title:
            return "", [], None, [], None, None

        cleaned = title
        version_tags: List[str] = []
        language_version: Optional[str] = None
        title_credits: List[str] = []
        work_source: Optional[str] = None
        covered_entity: Optional[str] = None

        # 1. Extract explicit feat / ft / featuring in brackets or standalone
        feat_bracket = r"[\(（【\[]\s*(?:feat\.?|ft\.?|featuring)\s+([^()（）【\]]+)[\)）】\]]"
        for m in re.finditer(feat_bracket, cleaned, flags=re.IGNORECASE):
            raw_c = m.group(1).strip()
            parts = re.split(r"\s*[/\\&、／+×,，]\s*", raw_c)
            for p in parts:
                p_c = re.sub(r"^[《「『“\"'\s]+|[》」』”\"'\s]+$", "", p).strip()
                if p_c and p_c.lower() not in NOISE_ARTISTS and p_c not in title_credits:
                    title_credits.append(p_c)

        # Strip feat bracket from title
        cleaned = re.sub(feat_bracket, " ", cleaned, flags=re.IGNORECASE)

        standalone_feat = r"\s+(?:feat\.?|ft\.?|featuring)\s+([^\(\[\)\]]+)$"
        m_s = re.search(standalone_feat, cleaned, flags=re.IGNORECASE)
        if m_s:
            raw_c = m_s.group(1).strip()
            parts = re.split(r"\s*[/\\&、／+×,，]\s*", raw_c)
            for p in parts:
                p_c = re.sub(r"^[《「『“\"'\s]+|[》」』”\"'\s]+$", "", p).strip()
                if p_c and p_c.lower() not in NOISE_ARTISTS and p_c not in title_credits:
                    title_credits.append(p_c)
            cleaned = cleaned[: m_s.start()].strip()

        # 2. Extract bracketed blocks: (...), [...], 【...】, （...）
        bracket_pattern = r"[\(（【\[]([^()（）【\]]*)[\)）】\]]"
        matches = re.findall(bracket_pattern, cleaned)

        def _extract_vtags(target_text: str):
            nonlocal language_version
            t_lower = target_text.lower().strip()
            c_tag = re.sub(r"^[^\w\u4e00-\u9fa5]+|[^\w\u4e00-\u9fa5]+$", "", t_lower)

            # Venue / Live patterns
            if re.search(r"^(?:live\s+(?:at|in|from)|recorded\s+(?:at|in|live)|unplugged\s+at)\b", t_lower):
                if "live" not in version_tags:
                    version_tags.append("live")
            if re.search(r"\b(?:world\s+tour|tour(?:\s+live)?|concert(?:\s+live)?|in\s+concert|live\s+session|live\s+sessions)\b$", t_lower):
                if "live" not in version_tags:
                    version_tags.append("live")
            if re.search(r"(?:巡回|巡回演唱会|巡演|专场|演唱会|现场版|现场录音|实况|舞台版|剧场版|周年版)$", t_lower):
                if "live" not in version_tags:
                    version_tags.append("live")
            if re.search(r"(?:音乐节|艺术节|演唱会|巡回)\s*(?:现场|实况|录音)", t_lower):
                if "live" not in version_tags:
                    version_tags.append("live")

            # Language versions
            for lang, keywords in LANGUAGE_VERSION_MAP.items():
                matched = False
                for kw in keywords:
                    if re.search(r"[\u4e00-\u9fa5]", kw):
                        if kw in t_lower:
                            matched = True
                            break
                    else:
                        pat = rf"(?:(?<=[\W\u4e00-\u9fa5])|^){re.escape(kw)}(?=(?:[\W\u4e00-\u9fa5]|$))"
                        if re.search(pat, t_lower):
                            matched = True
                            break
                if matched:
                    if not language_version:
                        language_version = lang
                    tag = f"{lang}_ver"
                    if tag not in version_tags:
                        version_tags.append(tag)
                    break

            # Version map
            for v_tag, keywords in VERSION_MAP.items():
                matched = False
                for kw in keywords:
                    kw_clean = kw.lower().strip(" .")
                    if c_tag == kw_clean:
                        matched = True
                        break
                    if re.search(r"[\u4e00-\u9fa5]", kw):
                        if kw in t_lower:
                            matched = True
                            break
                    else:
                        pat = rf"(?:(?<=[\W\u4e00-\u9fa5])|^){re.escape(kw)}(?=(?:[\W\u4e00-\u9fa5]|$))"
                        if re.search(pat, t_lower):
                            if kw == "version" and v_tag == "remaster" and len(t_lower.split()) > 1:
                                continue
                            matched = True
                            break
                if matched and v_tag not in version_tags:
                    version_tags.append(v_tag)

        for m in matches:
            norm_m = m.lower().strip()
            # Check Cover annotation
            cover_m = re.search(r"^(?:cover|翻唱)\b(?:\s*(?:by|:|：|自|之)?\s*([^\(\)（）]+))?", norm_m, flags=re.IGNORECASE)
            if cover_m:
                if "cover" not in version_tags:
                    version_tags.append("cover")
                if cover_m.group(1):
                    entity = re.sub(r"^[《「『“\"'\s]+|[》」』”\"'\s]+$", "", cover_m.group(1)).strip()
                    if entity and not covered_entity:
                        covered_entity = entity
            # Check work source
            if cls.is_work_source(m):
                if not work_source:
                    work_source = m.strip()

            if cls.is_version_or_context_note(m):
                _extract_vtags(m)
            else:
                # If m contains a dash separator, e.g. "The Show - Live at Wembley"
                parts = cls.split_title_segments(m)
                if len(parts) > 1:
                    for p in parts[1:]:
                        p_clean = p.strip()
                        if cls.is_version_or_context_note(p_clean):
                            _extract_vtags(p_clean)

        # Strip all bracket blocks from the core title
        prev = None
        while prev != cleaned:
            prev = cleaned
            cleaned = re.sub(bracket_pattern, " ", cleaned)

        # 3. Check trailing dash phrases: e.g. "Song - Live", "Song - 伴奏", "Song - Japanese Ver."
        dash_match = re.search(r"\s*[-–—]\s*([^–—-]*)$", cleaned)
        if dash_match:
            suffix_raw = dash_match.group(1).strip()
            if cls.is_work_source(suffix_raw):
                if not work_source:
                    work_source = suffix_raw
                cleaned = cleaned[: dash_match.start()].strip()
            elif cls.is_version_or_context_note(suffix_raw):
                _extract_vtags(suffix_raw)
                cleaned = cleaned[: dash_match.start()].strip()

        # Check explanatory subtitle phrases
        sub_match = re.search(SUBTITLE_PATTERN, cleaned, flags=re.IGNORECASE)
        if sub_match:
            sub_raw = cleaned[sub_match.start():].strip(" -–—/")
            if cls.is_work_source(sub_raw) and not work_source:
                work_source = sub_raw
            cleaned = cleaned[: sub_match.start()].strip()

        # 4. Check standalone trailing keywords
        for lang, keywords in LANGUAGE_VERSION_MAP.items():
            for kw in keywords:
                pat = rf"\s+{re.escape(kw)}$"
                if re.search(pat, cleaned, flags=re.IGNORECASE):
                    if not language_version:
                        language_version = lang
                    tag = f"{lang}_ver"
                    if tag not in version_tags:
                        version_tags.append(tag)
                    cleaned = re.sub(pat, "", cleaned, flags=re.IGNORECASE).strip()

        # Ambiguous standalone instrument or generic nouns that must NOT be stripped without punctuation or parentheses
        ambiguous_standalone = {"guitar", "piano", "version", "吉他", "钢琴"}

        for v_tag, keywords in VERSION_MAP.items():
            for kw in keywords:
                if kw.lower().strip(" .") in ambiguous_standalone:
                    continue
                pat = rf"\s+{re.escape(kw)}$"
                if re.search(pat, cleaned, flags=re.IGNORECASE):
                    if v_tag not in version_tags:
                        version_tags.append(v_tag)
                    cleaned = re.sub(pat, "", cleaned, flags=re.IGNORECASE).strip()

        # 5. Strip book title marks and quotation marks
        cleaned = re.sub(r"[《》「」『』\"“”'‘’]", " ", cleaned)

        # 6. Remove extra whitespace and trailing hyphens
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        cleaned = re.sub(r"\s*[-–—/]\s*$", "", cleaned).strip()

        core = cleaned if cleaned else title.strip()
        return core, version_tags, language_version, title_credits, work_source, covered_entity

    @classmethod
    def parse_title(cls, title: str) -> Tuple[str, List[str]]:
        """
        Extract core title and structured version tags (e.g. live, remix, instrumental).
        Returns (title_core, version_tags).
        """
        core, v_tags, _, _, _, _ = cls._parse_title_components(title)
        return core, v_tags

    @classmethod
    def clean_title(cls, title: str) -> str:
        """Strip noise and return core title."""
        core, _ = cls.parse_title(title)
        return core

    @classmethod
    def extract_title_variant_details(cls, title: str) -> List[Tuple[str, str, bool]]:
        """
        Extract title and alternate titles with (text, provenance, is_speculative).
        Provenance: 'original', 'bracket', 'dash', 'bilingual_segment'.
        """
        if not title:
            return []
        core = cls.clean_title(title)
        results: List[Tuple[str, str, bool]] = []
        seen: Set[str] = set()

        def add_v(t: str, prov: str, is_spec: bool):
            clean_t = cls.clean_title(t)
            if not clean_t:
                return
            has_cjk = bool(re.search(r"[\u4e00-\u9fa5\u3040-\u30ff]", clean_t))
            if not has_cjk and len(clean_t) < 2:
                return
            norm = clean_t.lower()
            if norm in seen:
                return
            seen.add(norm)
            results.append((clean_t, prov, is_spec))

        if core:
            add_v(core, "original", False)

        # Check bracketed segments
        bracket_pattern = r"[\(（【\[]([^()（）【\]]*)[\)）】\]]"
        for m in re.findall(bracket_pattern, title):
            m_clean = m.strip()
            # If bracket content itself has a dash separator (e.g. "The Show - Live at Wembley")
            parts = cls.split_title_segments(m_clean)
            if len(parts) > 1:
                for p in parts:
                    p_clean = p.strip()
                    if not cls.is_version_or_context_note(p_clean) and len(p_clean) >= 2:
                        add_v(p_clean, "bracket", False)
            elif not cls.is_version_or_context_note(m_clean) and len(m_clean) >= 2:
                add_v(m_clean, "bracket", False)

        # Check dash / slash separators (on title with brackets removed to avoid splitting bracket contents across outer title)
        title_no_brackets = re.sub(bracket_pattern, " ", title)
        parts = cls.split_title_segments(title_no_brackets)
        if len(parts) > 1:
            for p in parts:
                p_clean = p.strip()
                if cls.is_work_source(p_clean):
                    continue
                if re.search(r"^(?:cover|翻唱)\b", p_clean, flags=re.IGNORECASE):
                    continue
                if cls.is_version_or_context_note(p_clean):
                    continue
                add_v(p_clean, "dash", False)

        # Check bilingual segments from core title
        if core:
            bi_segs = cls.extract_bilingual_segments(core)
            for seg in bi_segs:
                add_v(seg, "bilingual_segment", True)

        # Keep max 4 variants
        return results[:4]

    @classmethod
    def extract_title_variants(cls, title: str) -> List[str]:
        """
        Extract title and any bracketed or dash-separated alternate titles.
        Useful for cross-lingual matches like '打上花火 (Uchiage Hanabi)' or
        '夜に駆ける - Racing into the Night'.
        """
        return [v[0] for v in cls.extract_title_variant_details(title)]

    @classmethod
    def parse_title_details(cls, title: str) -> ParsedTitleDetails:
        """
        Unified title parser returning structured ParsedTitleDetails.
        """
        if not title:
            return ParsedTitleDetails()
        core, v_tags, lang_ver, credits, w_src, cov_ent = cls._parse_title_components(title)
        v_details = cls.extract_title_variant_details(title)
        return ParsedTitleDetails(
            raw_title=title,
            core_title=core,
            title_variants=[v[0] for v in v_details],
            variant_details=v_details,
            version_tags=v_tags,
            language_version=lang_ver,
            title_credits=credits,
            work_source=w_src,
            covered_entity=cov_ent,
        )

    @classmethod
    def clean_artist(cls, artist: str) -> str:
        """Extract primary artist and clean delimiters."""
        if not artist:
            return ""
        pri, _ = cls.parse_artists([artist])
        return pri if pri else artist.strip()

    @classmethod
    def parse_artist_details(
        cls, artists: List[str], title_credits: Optional[List[str]] = None
    ) -> ParsedArtistDetails:
        """
        Structure artist information into primary, featured, character_voices,
        collaborators, bracketed aliases/readings, and publisher_or_project.
        Preserves non-delimited names with commas (e.g. 'Tyler, The Creator').
        """
        details = ParsedArtistDetails()
        if title_credits:
            for tc in title_credits:
                tc_clean = tc.strip()
                if tc_clean and tc_clean.lower() not in NOISE_ARTISTS and tc_clean not in details.title_credits:
                    details.title_credits.append(tc_clean)

        if not artists:
            return details

        for raw in artists:
            if not raw:
                continue

            cleaned_raw = re.sub(
                r"\s*[(（]\s*(?:Composer|Lyricist|Producer|Arranger|Vocalist|Featured|Soloist|作词|作曲|编曲|演唱|制作人)[^)）]*[)）]",
                "",
                raw,
                flags=re.IGNORECASE,
            ).strip()

            # Strip book title marks or quotes wrapping the artist name (e.g. 『ユイカ』 -> ユイカ)
            unwrapped = re.sub(r"^[《「『“\"'\s]+|[》」』”\"'\s]+$", "", cleaned_raw).strip()
            if unwrapped and unwrapped != cleaned_raw:
                if cleaned_raw not in details.aliases:
                    details.aliases.append(cleaned_raw)
                cleaned_raw = unwrapped

            # Check if parenthetical CV or alias:
            alias_m = re.match(r"^([^(（]+)[(（]([^)）]+)[)）]$", cleaned_raw)
            if alias_m:
                main_p = alias_m.group(1).strip()
                inner = alias_m.group(2).strip()
                is_cv = bool(re.search(r"^(?:cv[:\.\s]|voice[:\.\s]|声优[:\.\s])", inner, flags=re.IGNORECASE))
                cv_name = re.sub(r"^(?:cv[:\.\s]|voice[:\.\s]|声优[:\.\s])\s*", "", inner, flags=re.IGNORECASE).strip()
                if is_cv and cv_name:
                    if cv_name not in details.character_voices:
                        details.character_voices.append(cv_name)
                    cleaned_raw = main_p
                else:
                    if cv_name and cv_name not in details.aliases:
                        details.aliases.append(cv_name)
                    cleaned_raw = main_p

            # Split on explicit featured artist keywords
            feat_split = re.split(r"\s+(?:feat\.?|ft\.?|featuring|with)\s+", cleaned_raw, flags=re.IGNORECASE)
            main_chunk = feat_split[0].strip()
            feat_chunks = feat_split[1:] if len(feat_split) > 1 else []

            for fc in feat_chunks:
                f_parts = re.split(r"\s*[/\\&、／+×]\s*", fc)
                for fp in f_parts:
                    fp_clean = fp.strip()
                    if fp_clean and fp_clean.lower() not in NOISE_ARTISTS and fp_clean not in details.featured:
                        details.featured.append(fp_clean)

            collab_parts = re.split(r"\s*[/\\&、／+×]\s*", main_chunk)
            valid_collab = [p.strip() for p in collab_parts if p.strip() and p.strip().lower() not in NOISE_ARTISTS]

            if valid_collab:
                if not details.primary:
                    details.primary = valid_collab[0]
                    for other in valid_collab[1:]:
                        if other not in details.collaborators:
                            details.collaborators.append(other)
                else:
                    for other in valid_collab:
                        if other not in details.collaborators and other != details.primary:
                            details.collaborators.append(other)

        names: List[str] = []
        if details.primary:
            names.append(details.primary)
        for n in details.character_voices + details.collaborators + details.featured + details.aliases:
            if n and n not in names and n.lower() not in NOISE_ARTISTS:
                names.append(n)
        details.all_names = names

        if details.primary:
            from applemusic.matcher.artist_aliases import are_artists_equivalent, _strip_diacritics
            pri_norm = _strip_diacritics(details.primary.lower().strip())
            p_clean = re.sub(r"[^\w\s]", "", pri_norm).strip()
            if pri_norm in PROJECT_OR_PUBLISHER_ENTITIES or p_clean in PROJECT_OR_PUBLISHER_ENTITIES:
                details.publisher_or_project = details.primary
            else:
                for proj in PROJECT_OR_PUBLISHER_ENTITIES:
                    if are_artists_equivalent(details.primary, proj):
                        details.publisher_or_project = details.primary
                        break

        return details

    @classmethod
    def parse_artists(cls, artists: List[str]) -> Tuple[str, List[str]]:
        """
        Extract primary artist and list of featured/collaborative artists.
        """
        details = cls.parse_artist_details(artists)
        sec: List[str] = []
        for n in details.collaborators + details.featured + details.character_voices + details.aliases:
            if n and n not in sec and n != details.primary:
                sec.append(n)
        return details.primary, sec

    @classmethod
    def generate_tiered_queries(
        cls,
        title: str,
        artists: List[str],
        album: Optional[str] = None,
        version_tags: Optional[List[str]] = None,
    ) -> List[Tuple[int, str]]:
        """
        Generate prioritized multi-tier search queries for Apple Music Catalog:
        - Tier 1 (Strict): core_title + primary_artist
        - Tier 2 (Combined / Collaborators): core_title + all artists
        - Tier 3 (Version-aware): core_title + version keyword (if version exists)
        - Tier 4 (Fallback): core_title alone
        Returns list of (tier_level, query_str).
        """
        core_t, tags = cls.parse_title(title)
        all_tags = list(dict.fromkeys((version_tags or []) + tags))
        primary_artist, featured = cls.parse_artists(artists)

        # Extract title variants (e.g. bracketed English title, translated subtitle, dash subtitle)
        variants = cls.extract_title_variants(title)
        sub_titles = [v for v in variants if v.lower() != core_t.lower() and len(v) >= 2]

        queries: List[Tuple[int, str]] = []
        seen = set()

        def add_q(tier: int, q_str: str):
            # Clean search query: strip brackets, book marks, and excess spaces
            clean_q = re.sub(r"[()（）【】\[\]《》「」『』\"]", " ", q_str)
            clean_q = re.sub(r"\s+", " ", clean_q).strip()
            if clean_q and clean_q.lower() not in seen:
                seen.add(clean_q.lower())
                queries.append((tier, clean_q))

        # Tier 1: Strict core title + primary artist
        if primary_artist:
            add_q(1, f"{core_t} {primary_artist}")
            # If there is an extracted subtitle (e.g. English title in brackets), also add as Tier 1
            for sub in sub_titles:
                add_q(1, f"{sub} {primary_artist}")

            # If there is a version tag (like live or remix), also create a versioned Tier 1 query
            if all_tags:
                tag_label = all_tags[0]
                add_q(1, f"{core_t} {primary_artist} {tag_label}")

            # Cross-lingual alias / Romaji variant
            from applemusic.matcher.artist_aliases import get_artist_aliases
            for alias in get_artist_aliases(primary_artist):
                if alias.lower() != primary_artist.lower():
                    add_q(2, f"{core_t} {alias}")
                    for sub in sub_titles:
                        add_q(2, f"{sub} {alias}")
                    break
            romaji_artist = cls.japanese_to_romaji(primary_artist)
            if romaji_artist and romaji_artist != primary_artist.lower():
                add_q(2, f"{core_t} {romaji_artist}")
                for sub in sub_titles:
                    add_q(2, f"{sub} {romaji_artist}")

        # Tier 2: Subtitle alone (vital when candidate has English title only)
        for sub in sub_titles:
            add_q(2, sub)

        # Tier 2: Collaborator variants
        if featured:
            add_q(2, f"{core_t} {primary_artist} {featured[0]}")
            add_q(2, f"{core_t} {' '.join(artists)}")

        # Tier 3: Version tag with core title
        if all_tags and not primary_artist:
            add_q(3, f"{core_t} {all_tags[0]}")

        # Tier 4: Core title alone (fallback)
        add_q(4, core_t)

        return queries

    @classmethod
    def generate_relaxed_queries(
        cls,
        title: str,
        artists: List[str],
        album: Optional[str] = None,
        version_tags: Optional[List[str]] = None,
    ) -> List[Tuple[int, str]]:
        """
        Generate deep relaxed / fallback queries specifically for retry / rematch.
        - Strips all parenthetical explanations, OST/theme song suffixes
        - Filters out noise artists (e.g. '群星', '未知歌手')
        - Creates minimal query variants (core title alone, punctuation-stripped, artist-isolated)
        """
        core_t, tags = cls.parse_title(title)
        primary_artist, _ = cls.parse_artists(artists)

        queries: List[Tuple[int, str]] = []
        seen = set()

        def add_q(tier: int, q_str: str):
            clean_q = re.sub(r"\s+", " ", q_str).strip()
            if clean_q and clean_q.lower() not in seen:
                seen.add(clean_q.lower())
                queries.append((tier, clean_q))

        # 1. Clean Core Title + Primary Artist
        if primary_artist:
            add_q(1, f"{core_t} {primary_artist}")
            from applemusic.matcher.artist_aliases import get_artist_aliases
            for alias in get_artist_aliases(primary_artist):
                if alias.lower() != primary_artist.lower():
                    add_q(2, f"{core_t} {alias}")
                    break
            romaji_artist = cls.japanese_to_romaji(primary_artist)
            if romaji_artist and romaji_artist != primary_artist.lower():
                add_q(2, f"{core_t} {romaji_artist}")

        # If core title contains ' - ' (e.g. 'Song - Artist' or 'Song - Fluff')
        if " - " in core_t:
            prefix_t = core_t.split(" - ", 1)[0].strip()
            if prefix_t and prefix_t.lower() != core_t.lower():
                if primary_artist:
                    add_q(1, f"{prefix_t} {primary_artist}")
                add_q(2, prefix_t)

        # 2. Clean Core Title alone (broadest catalog search)
        add_q(2, core_t)

        # 3. Punctuation-stripped Core Title + Primary Artist
        no_punct_title = re.sub(r"[^\w\s\u4e00-\u9fa5]", " ", core_t)
        no_punct_title = re.sub(r"\s+", " ", no_punct_title).strip()
        if no_punct_title and no_punct_title.lower() != core_t.lower():
            if primary_artist:
                add_q(3, f"{no_punct_title} {primary_artist}")
            add_q(3, no_punct_title)

        # 4. If album provided, try Core Title + Album
        if album:
            clean_alb, _ = cls.parse_title(album)
            if clean_alb:
                add_q(4, f"{core_t} {clean_alb}")

        return queries

    @classmethod
    def generate_search_queries(cls, title: str, artists: List[str]) -> List[str]:
        """Backward-compatible query generator."""
        tiered = cls.generate_tiered_queries(title, artists)
        return [q for _, q in tiered]
