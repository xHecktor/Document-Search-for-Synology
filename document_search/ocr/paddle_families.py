"""PP-OCRv5 family registry, schema 1, PaddleOCR 3.7.0 only.

Sources (not latest):
https://github.com/PaddlePaddle/PaddleOCR/blob/v3.7.0/docs/version3.x/algorithm/PP-OCRv5/PP-OCRv5_multi_languages.en.md
https://github.com/PaddlePaddle/PaddleOCR/blob/v3.7.0/paddleocr/_pipelines/ocr.py
https://github.com/PaddlePaddle/PaddleOCR/blob/v3.7.0/paddleocr/_utils/langs.py

The table overlaps Russian/Belarusian/Ukrainian and Kurdish. Canonical routing
follows 3.7.0's ordered branches: Latin before Arabic, eslav before Cyrillic.
Only abbreviations present in both documentation and the pinned routing are
included. The mismatching ab/abq, av/ava, ce/che, lki/lbe and ang/Angika rows are
not guessed. English is additionally retained in Latin for existing users.
"""
from dataclasses import dataclass

SCHEMA = 1
PADDLE_VERSION = '3.7.0'
DETECTOR = 'PP-OCRv5_mobile_det'
ORIENTATION = 'PP-LCNet_x1_0_doc_ori'

@dataclass(frozen=True)
class Family:
    key: str
    model: str
    languages: tuple
    text: str
    fonts: tuple

FAMILIES = {
    'latin': Family('latin', 'latin_PP-OCRv5_mobile_rec', (('afr', 'af'), ('aze', 'az'), ('bos', 'bs'), ('cat', 'ca'), ('ces', 'cs'), ('cym', 'cy'), ('dan', 'da'), ('deu', 'de'), ('spa', 'es'), ('est', 'et'), ('eus', 'eu'), ('fin', 'fi'), ('fra', 'fr'), ('gle', 'ga'), ('glg', 'gl'), ('hrv', 'hr'), ('hun', 'hu'), ('ind', 'id'), ('isl', 'is'), ('ita', 'it'), ('kmr', 'ku'), ('lat', 'la'), ('ltz', 'lb'), ('lit', 'lt'), ('lav', 'lv'), ('mri', 'mi'), ('msa', 'ms'), ('mlt', 'mt'), ('nld', 'nl'), ('nor', 'no'), ('oci', 'oc'), ('pli', 'pi'), ('pol', 'pl'), ('por', 'pt'), ('que', 'qu'), ('roh', 'rm'), ('ron', 'ro'), ('srp_latn', 'rs_latin'), ('slk', 'sk'), ('slv', 'sl'), ('sqi', 'sq'), ('swe', 'sv'), ('swa', 'sw'), ('fil', 'tl'), ('tur', 'tr'), ('uzb', 'uz'), ('vie', 'vi'), ('eng', 'en')), 'Grüße 4826', ('Arial', 'DejaVu Sans')),
    'eslav': Family('eslav', 'eslav_PP-OCRv5_mobile_rec', (('bel', 'be'), ('rus', 'ru'), ('ukr', 'uk'), ('eng', 'en')), 'Привет 4826', ('Arial', 'DejaVu Sans')),
    'cyrillic': Family('cyrillic', 'cyrillic_PP-OCRv5_mobile_rec', (('ady', 'ady'), ('bak', 'ba'), ('bul', 'bg'), ('bua', 'bua'), ('chv', 'cv'), ('dar', 'dar'), ('inh', 'inh'), ('kaa', 'kaa'), ('kbd', 'kbd'), ('kaz', 'kk'), ('kom', 'kv'), ('kir', 'ky'), ('lez', 'lez'), ('mhr', 'mhr'), ('mkd', 'mk'), ('mon', 'mn'), ('mol', 'mo'), ('oss', 'os'), ('srp', 'rs_cyrillic'), ('sah', 'sah'), ('tab', 'tab'), ('tgk', 'tg'), ('tat', 'tt'), ('tyv', 'tyv'), ('udm', 'udm'), ('xal', 'xal'), ('eng', 'en')), 'Български 4826', ('Arial', 'DejaVu Sans')),
    'korean': Family('korean', 'korean_PP-OCRv5_mobile_rec', (('kor', 'korean'), ('eng', 'en')), '한국어 4826', ('Malgun Gothic', 'Noto Sans CJK KR')),
    'arabic': Family('arabic', 'arabic_PP-OCRv5_mobile_rec', (('ara', 'ar'), ('bal', 'bal'), ('fas', 'fa'), ('pus', 'ps'), ('snd', 'sd'), ('uig', 'ug'), ('urd', 'ur'), ('eng', 'en')), 'مرحبا 4826', ('Arial', 'Noto Sans Arabic', 'DejaVu Sans')),
    'devanagari': Family('devanagari', 'devanagari_PP-OCRv5_mobile_rec', (('bgc', 'bgc'), ('bih', 'bh'), ('bho', 'bho'), ('gom', 'gom'), ('hin', 'hi'), ('mag', 'mah'), ('mai', 'mai'), ('mar', 'mr'), ('nep', 'ne'), ('new', 'new'), ('san', 'sa'), ('sck', 'sck'), ('eng', 'en')), 'हिन्दी 4826', ('Nirmala UI', 'Noto Sans Devanagari')),
    'th': Family('th', 'th_PP-OCRv5_mobile_rec', (('tha', 'th'), ('eng', 'en')), 'ภาษาไทย 4826', ('Leelawadee UI', 'Noto Sans Thai')),
    'el': Family('el', 'el_PP-OCRv5_mobile_rec', (('ell', 'el'), ('eng', 'en')), 'Ελληνικά 4826', ('Arial', 'DejaVu Sans')),
    'ta': Family('ta', 'ta_PP-OCRv5_mobile_rec', (('tam', 'ta'), ('eng', 'en')), 'தமிழ் 4826', ('Nirmala UI', 'Noto Sans Tamil')),
    'te': Family('te', 'te_PP-OCRv5_mobile_rec', (('tel', 'te'), ('eng', 'en')), 'తెలుగు 4826', ('Nirmala UI', 'Noto Sans Telugu')),
    'en': Family('en', 'en_PP-OCRv5_mobile_rec', (('eng', 'en'),), 'English 4826', ('Arial', 'DejaVu Sans')),
    'standard': Family('standard', 'PP-OCRv5_server_rec', (('chi_sim', 'ch'), ('chi_tra', 'chinese_cht'), ('jpn', 'japan'), ('eng', 'en')), '中文 日本語 4826', ('Microsoft YaHei', 'Yu Gothic', 'Noto Sans CJK SC')),
}


def candidates(codes, available=None):
    selected = set(codes)
    return tuple(key for key, family in FAMILIES.items()
                 if (available is None or key in available)
                 and selected and selected <= {code for code, lang in family.languages})


def select(codes, available=None):
    choices = candidates(codes, available)
    return choices[0] if choices else None


def app_languages(keys):
    return tuple(sorted({code for key in keys for code, lang in FAMILIES[key].languages}))


def model_names(keys, *, orientation=True):
    return tuple(dict.fromkeys((DETECTOR, *((ORIENTATION,) if orientation else ()),
                               *(FAMILIES[key].model for key in keys))))


LANGUAGE_NAMES = {
    'ady':'Adygeisch','bak':'Baschkirisch','bal':'Belutschisch','bgc':'Haryanvi',
    'bho':'Bhojpuri','bih':'Bihari','bua':'Burjatisch','chv':'Tschuwaschisch',
    'dar':'Darginisch','gom':'Konkani','inh':'Inguschisch','kaa':'Karakalpakisch',
    'kbd':'Kabardinisch','kom':'Komi','lez':'Lesgisch','mag':'Magahi','mai':'Maithili',
    'mhr':'Mari','mol':'Moldauisch','new':'Newari','oss':'Ossetisch','pli':'Pali',
    'roh':'Rätoromanisch','sah':'Jakutisch','sck':'Sadri','tab':'Tabassaranisch',
    'tyv':'Tuwinisch','udm':'Udmurtisch','xal':'Kalmückisch'}
