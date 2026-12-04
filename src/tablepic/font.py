'''
字体的解析、校验与缺字检查。

约定：
- 不传 font_path 时使用内置字体（Noto Sans SC 的 GBK 子集，覆盖中英文及常用符号），不再按操作系统猜测系统字体。
- 用户通过 font_path 指定字体文件，只支持文件路径（str 或 os.PathLike）。
- 渲染前检查字体是否覆盖全部待渲染的字符，缺字时抛出 MissingGlyphError，由用户更换字体文件。
'''
import atexit
import os
import struct
import tempfile
import unicodedata
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from importlib import resources

from PIL import ImageFont, features

BUNDLED_FONT_NAME = 'NotoSansSC-GBK.otf'
BUNDLED_FONT_FAMILY = 'Noto Sans SC'
BUNDLED_FONT_COVERAGE = '中文（简体、繁体常用字）、英文及常用符号'
# 列出缺字时的上限，超出部分以“等共 N 个”概括
MAX_LISTED_CHARS = 20

if hasattr(ImageFont, 'Layout'):
    _BASIC, _RAQM = ImageFont.Layout.BASIC, ImageFont.Layout.RAQM
else:  # 旧版 Pillow 使用模块级排版引擎常量
    _BASIC, _RAQM = ImageFont.LAYOUT_BASIC, ImageFont.LAYOUT_RAQM
_LAYOUT_ENGINES = {'basic': _BASIC, 'raqm': _RAQM, None: None}
_layout_engine = ContextVar('tablepic_layout_engine', default=_BASIC)


class FontError(Exception):
    '''字体相关错误的基类。'''


class FontNotFoundError(FontError):
    '''字体文件不存在，或无法加载。'''


class MissingGlyphError(FontError):
    '''字体不包含某些待渲染的字符。'''


@lru_cache(maxsize=1)
def bundled_font_path() -> str:
    '''
    内置字体文件路径。常规安装下就是包目录里的文件；
    如果包被打进 zip 之类的归档，则释放到临时文件，进程退出时清理。
    '''
    resource = resources.files(__package__).joinpath('fonts').joinpath(BUNDLED_FONT_NAME)
    try:
        path = os.fspath(resource)
    except TypeError:
        path = str(resource)
    if os.path.isfile(path):
        return path
    fd, path = tempfile.mkstemp(prefix='tablepic-', suffix=f'-{BUNDLED_FONT_NAME}')
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(resource.read_bytes())
    except BaseException:
        _remove_quietly(path)
        raise
    atexit.register(_remove_quietly, path)
    return path


def _remove_quietly(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def resolve_font_path(font_path=None) -> str:
    '''
    把用户传入的 font_path 解析为可用的字体文件路径。
    :param font_path: None 表示使用内置字体；否则为字体文件路径（str 或 os.PathLike）。
    :return: 字体文件路径。
    :raises FontError: font_path 的类型不受支持。
    :raises FontNotFoundError: 字体文件不存在。
    '''
    if font_path is None:
        return bundled_font_path()
    if isinstance(font_path, (bytes, bytearray)) or hasattr(font_path, 'read'):
        raise FontError(f'font_path 仅支持字体文件路径（str 或 os.PathLike），当前类型：{type(font_path).__name__}')
    try:
        path = os.fspath(font_path)
    except TypeError as e:
        raise FontError(f'font_path 仅支持字体文件路径（str 或 os.PathLike），当前类型：{type(font_path).__name__}') from e
    if not isinstance(path, str):
        raise FontError('font_path 仅支持字体文件路径（str 或 os.PathLike）')
    if not os.path.isfile(path):
        raise FontNotFoundError(f'字体文件不存在：{path}')
    return path


@contextmanager
def layout_engine_scope(name):
    '''设置当前上下文的文字排版引擎。传入 None 时由 Pillow 选择引擎。'''
    try:
        engine = _LAYOUT_ENGINES[name]
    except (KeyError, TypeError):
        raise ValueError(f"layout_engine 应为 'basic'、'raqm' 或 None，收到 {name!r}") from None
    if engine == _RAQM and not features.check('raqm'):
        raise ValueError('当前 Pillow 不支持 raqm 排版引擎')
    token = _layout_engine.set(engine)
    try:
        yield
    finally:
        _layout_engine.reset(token)


def _truetype(path: str, font_size, index: int, layout_engine) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(path, font_size, index=index, layout_engine=layout_engine)
    except OSError as e:
        raise FontNotFoundError(f'无法加载字体文件 {path}：{e}') from e


def load_font(font_path, font_size, index: int = 0) -> ImageFont.FreeTypeFont:
    '''
    加载字体，每次返回新的字体对象，不做缓存。
    公开接口使用它：调用方拿到字体对象后可能修改它（例如可变字体的字重轴），不应影响后续渲染。
    :raises FontNotFoundError: 字体无法加载。
    '''
    return _truetype(font_path, font_size, index, _layout_engine.get())


@lru_cache(maxsize=32)
def _font_object(path: str, mtime_ns: int, file_size: int, font_size, index: int, layout_engine) -> ImageFont.FreeTypeFont:
    return _truetype(path, font_size, index, layout_engine)


def load_font_cached(font_path, font_size, index: int = 0) -> ImageFont.FreeTypeFont:
    '''
    供渲染过程内部使用：同一个 (字体文件, 字号, face, 排版引擎) 在进程内只加载一次，之后复用同一个字体对象。
    font_path 应已经过 resolve_font_path 或 check_font_coverage 校验。
    缓存键包含文件的修改时间与大小，文件被替换后会重新加载。
    :raises FontNotFoundError: 字体无法加载。
    '''
    path = os.fspath(font_path)
    try:
        stat = os.stat(path)
    except OSError as e:
        raise FontNotFoundError(f'无法加载字体文件 {path}：{e}') from e
    return _font_object(path, stat.st_mtime_ns, stat.st_size, font_size, index, _layout_engine.get())


def _u16(data: bytes, offset: int) -> int:
    return struct.unpack_from('>H', data, offset)[0]


def _u32(data: bytes, offset: int) -> int:
    return struct.unpack_from('>I', data, offset)[0]


def read_codepoints(font_data: bytes, index: int = 0):
    '''
    解析字体文件的 cmap 表，返回有字形映射的全部 Unicode 码点集合。
    支持 .ttf / .otf / .ttc 以及 cmap format 4、12、13；无法解析的格式返回 None。
    '''
    try:
        # .ttc：文件头给出各个 face 在文件中的偏移
        if font_data[:4] == b'ttcf':
            base = _u32(font_data, 12 + 4 * index)
        else:
            base = 0
        tables = {}
        for i in range(_u16(font_data, base + 4)):
            tables[font_data[base + 12 + 16 * i: base + 16 + 16 * i]] = _u32(font_data, base + 20 + 16 * i)
        cmap = tables[b'cmap']
        # 优先使用覆盖面最大的子表：Windows 全 Unicode(3,10)、Unicode 全(0,4/0,6)、Windows BMP(3,1)
        priority = {(3, 10): 4, (0, 4): 4, (0, 6): 4, (3, 1): 3, (0, 3): 3, (0, 2): 2, (0, 1): 1}
        best_score, best_offset = -1, None
        for i in range(_u16(font_data, cmap + 2)):
            platform, encoding, offset = _u16(font_data, cmap + 4 + 8 * i), _u16(font_data, cmap + 6 + 8 * i), _u32(font_data, cmap + 8 + 8 * i)
            score = priority.get((platform, encoding), -1)
            if score > best_score and _u16(font_data, cmap + offset) in (4, 12, 13):
                best_score, best_offset = score, cmap + offset
        if best_offset is None:
            return None
        subtable, codepoints = best_offset, set()
        if _u16(font_data, subtable) == 4:
            segment_count = _u16(font_data, subtable + 6) // 2
            ends, starts = subtable + 14, subtable + 16 + _u16(font_data, subtable + 6)
            deltas, ranges = starts + 2 * segment_count, starts + 4 * segment_count
            for i in range(segment_count):
                end, start = _u16(font_data, ends + 2 * i), _u16(font_data, starts + 2 * i)
                delta, range_offset = _u16(font_data, deltas + 2 * i), _u16(font_data, ranges + 2 * i)
                if start == 0xFFFF:
                    continue
                if range_offset == 0:
                    codepoints.update(c for c in range(start, end + 1) if (c + delta) & 0xFFFF)
                else:
                    codepoints.update(c for c in range(start, end + 1)
                                      if _u16(font_data, ranges + 2 * i + range_offset + 2 * (c - start)))
        else:  # format 12 / 13
            for i in range(_u32(font_data, subtable + 12)):
                start, end, glyph = struct.unpack_from('>III', font_data, subtable + 16 + 12 * i)
                codepoints.update(range(start + (glyph == 0), end + 1))
        return frozenset(codepoints)
    except (struct.error, IndexError, KeyError):
        return None


@lru_cache(maxsize=32)
def _codepoints(path: str, mtime_ns: int, size: int, index: int):
    with open(path, 'rb') as f:
        return read_codepoints(f.read(), index)


def codepoints(font_path: str, index: int = 0):
    '''字体文件中有字形映射的 Unicode 码点集合；无法解析时返回 None。结果按文件缓存，文件变化后自动重新解析。'''
    stat = os.stat(font_path)
    return _codepoints(font_path, stat.st_mtime_ns, stat.st_size, index)


# 空白、控制、格式字符不对应字形，不做检查
_IGNORED_CATEGORIES = frozenset(('Cc', 'Cf', 'Zs', 'Zl', 'Zp'))


def _describe(chars) -> str:
    shown = ' '.join(f'{ch}(U+{ord(ch):04X})' for ch in chars[:MAX_LISTED_CHARS])
    return shown + (f' 等共 {len(chars)} 个' if len(chars) > MAX_LISTED_CHARS else '')


def check_font_coverage(texts_by_font: dict) -> None:
    '''
    检查每个字体是否覆盖它要渲染的全部字符。
    :param texts_by_font: {字体文件路径: [文本, ...]}，非字符串的文本会被忽略。
    :raises FontNotFoundError: 字体无法加载。
    :raises MissingGlyphError: 字体缺少某些字符。
    '''
    bundled = bundled_font_path()
    for font_path, texts in texts_by_font.items():
        font_path = resolve_font_path(font_path)
        load_font_cached(font_path, 20)
        mapped = codepoints(font_path)
        if mapped is None:
            continue
        chars = sorted({ch for text in texts if isinstance(text, str) for ch in text
                        if unicodedata.category(ch) not in _IGNORED_CATEGORIES}, key=ord)
        missing = [ch for ch in chars if ord(ch) not in mapped]
        if not missing:
            continue
        if font_path == bundled:
            raise MissingGlyphError(
                f'内置字体（{BUNDLED_FONT_FAMILY}，GBK 子集）不支持以下 {len(missing)} 个字符：{_describe(missing)}。'
                f'内置字体覆盖{BUNDLED_FONT_COVERAGE}；其他文字（如韩文、emoji）请通过 font_path 参数'
                f'指定包含这些字符的字体文件。')
        raise MissingGlyphError(
            f'字体文件 {font_path} 不支持以下 {len(missing)} 个字符：{_describe(missing)}。'
            f'请更换为包含这些字符的字体文件。')
