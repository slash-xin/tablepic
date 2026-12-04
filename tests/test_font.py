'''内置字体、字体文件解析与缺字检查的测试。不依赖任何系统字体。'''
import hashlib
import inspect
import io
import json
import os
import pathlib
from functools import partial

import pytest
from PIL import Image, ImageFont, features

import tablepic as tp
from tablepic import font as font_module, main as main_module

FONT_DIR = pathlib.Path(font_module.__file__).parent / 'fonts'
MANIFEST = json.loads((FONT_DIR / 'manifest.json').read_text(encoding='utf-8'))
TITLES = [{'content': '标题 Title', 'padding_b': 0}]
LEGACY_TITLES = [{'content': '标题 Title'}]
KOREAN = '서울'
if hasattr(ImageFont, 'Layout'):
    BASIC, RAQM = ImageFont.Layout.BASIC, ImageFont.Layout.RAQM
else:
    BASIC, RAQM = ImageFont.LAYOUT_BASIC, ImageFont.LAYOUT_RAQM


def sha256(path) -> str:
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


@pytest.fixture
def latin_only_font(tmp_path):
    '''一个只含拉丁字符的字体文件（取 Pillow 内嵌的默认字体），充当“用户指定但不包含中文”的字体。'''
    try:
        data = ImageFont.load_default(20).path.getvalue()
    except (AttributeError, TypeError):
        pytest.skip('需要 Pillow >= 10.1')
    path = tmp_path / 'latin-only.ttf'
    path.write_bytes(data)
    return path


# ---------- 内置字体资源 ----------

def test_bundled_font_file_matches_manifest():
    path = FONT_DIR / font_module.BUNDLED_FONT_NAME
    assert path.is_file()
    assert sha256(path) == MANIFEST['subset']['sha256']
    assert (FONT_DIR / 'OFL.txt').is_file()


def test_bundled_font_is_used_by_default():
    assert font_module.resolve_font_path(None) == font_module.bundled_font_path()
    assert tp.main.get_font(None, 20).getname() == ('Noto Sans SC', 'Regular')


@pytest.mark.parametrize('api', ['complex_table_pic', 'generate_table_pic'])
def test_apis_render_without_font_path(api):
    if api == 'complex_table_pic':
        image = tp.complex_table_pic(2, 2, TITLES, {'content': ['区域', '指标', '华东', '1,200']})
    else:
        image = tp.generate_table_pic(2, 2, LEGACY_TITLES, {'content': ['区域', '指标']}, {'content': [['华东', '1,200']]})
    assert isinstance(image, Image.Image)


def test_bundled_font_covers_chinese_english_and_symbols():
    text = '简体 繁體 堃喆昇 ABC abc 1,234.56% ①㎡ ℃ ±√ → αβγ タワー'
    tp.complex_table_pic(1, 1, TITLES, {'content': [text]})  # 不抛异常即通过


def test_bundled_font_falls_back_to_temp_file_when_not_on_disk(monkeypatch):
    '''包被打进 zip 等归档时，内置字体不在磁盘上，应释放为临时文件。'''
    real_path = font_module.bundled_font_path()

    class MemoryResource:
        def joinpath(self, *parts):
            return self

        def __str__(self):
            return 'memory://tablepic/fonts/NotoSansSC-GBK.otf'

        def read_bytes(self):
            return pathlib.Path(real_path).read_bytes()

    monkeypatch.setattr(font_module.resources, 'files', lambda package: MemoryResource())
    font_module.bundled_font_path.cache_clear()
    try:
        path = font_module.bundled_font_path()
        assert pathlib.Path(path).is_file()
        assert ImageFont.truetype(path, 20).getname() == ('Noto Sans SC', 'Regular')
    finally:
        font_module.bundled_font_path.cache_clear()


# ---------- 缺字 ----------

def test_error_hierarchy():
    assert issubclass(tp.FontNotFoundError, tp.FontError)
    assert issubclass(tp.MissingGlyphError, tp.FontError)


@pytest.mark.parametrize('text', [f'{KOREAN} 한국어', '😀 emoji', '𠀾'])
def test_missing_glyph_with_bundled_font_raises(text):
    with pytest.raises(tp.MissingGlyphError) as excinfo:
        tp.complex_table_pic(1, 1, TITLES, {'content': [text]})
    message = str(excinfo.value)
    assert text.strip()[0] in message and 'font_path' in message


@pytest.mark.parametrize('part', ['title', 'footnote', 'cell'])
def test_missing_glyph_is_checked_for_every_part(part):
    titles, cells, footnotes = TITLES, {'content': ['表格']}, []
    if part == 'title':
        titles = [{'content': KOREAN}]
    elif part == 'footnote':
        footnotes = [{'content': KOREAN}]
    else:
        cells = {'content': [KOREAN]}
    with pytest.raises(tp.MissingGlyphError):
        tp.complex_table_pic(1, 1, titles, cells, footnote_list=footnotes)


def test_legacy_api_checks_missing_glyph_too():
    with pytest.raises(tp.MissingGlyphError):
        tp.generate_table_pic(2, 1, LEGACY_TITLES, {'content': [KOREAN]}, {'content': [['a']]})


def test_whitespace_and_control_characters_are_not_checked():
    tp.complex_table_pic(1, 1, TITLES, {'content': ['a\u00a0b\n\u200b\t c']})


def test_missing_glyph_list_is_truncated(latin_only_font):
    text = ''.join(chr(0xAC00 + i) for i in range(font_module.MAX_LISTED_CHARS + 5))
    with pytest.raises(tp.MissingGlyphError) as excinfo:
        tp.complex_table_pic(1, 1, [{'content': 'Title'}], {'content': [text]}, font_path=latin_only_font)
    assert f'等共 {len(text)} 个' in str(excinfo.value)


# ---------- 用户指定字体 ----------

def test_user_font_path_is_used(latin_only_font):
    image = tp.complex_table_pic(2, 2, [{'content': 'Title', 'padding_b': 0}], {'content': ['abc', '123', 'x', 'y']}, str(latin_only_font))
    assert isinstance(image, Image.Image)


def test_user_font_accepts_pathlib_and_keeps_positional_arguments(tmp_path, latin_only_font):
    assert font_module.resolve_font_path(latin_only_font) == str(latin_only_font)
    out = tmp_path / 'table.png'
    tp.complex_table_pic(1, 1, TITLES, {'content': ['a']}, None, str(out))  # font_path、img_path 的位置不变
    assert out.is_file()


def test_user_font_without_needed_glyph_raises(latin_only_font):
    with pytest.raises(tp.MissingGlyphError) as excinfo:
        tp.complex_table_pic(1, 1, TITLES, {'content': ['表格']}, font_path=latin_only_font)
    message = str(excinfo.value)
    assert str(latin_only_font) in message and '表' in message and '格' in message and '请更换' in message


def test_per_cell_font_is_validated(tmp_path, latin_only_font):
    cells = {'content': [['abc', 'abc'], ['表格', 'abc']], 'font_path': {'r1': str(latin_only_font)}}
    with pytest.raises(tp.MissingGlyphError):
        tp.complex_table_pic(2, 2, TITLES, cells)
    with pytest.raises(tp.FontNotFoundError):
        tp.complex_table_pic(1, 1, TITLES, {'content': ['a'], 'font_path': {'0-0': str(tmp_path / 'missing.ttf')}})
    with pytest.raises(tp.FontNotFoundError):
        tp.complex_table_pic(1, 1, [{'content': 't', 'font_path': str(tmp_path / 'missing.ttf')}], {'content': ['a']})


def test_missing_or_unloadable_font_file_raises(tmp_path):
    with pytest.raises(tp.FontNotFoundError):
        tp.complex_table_pic(1, 1, TITLES, {'content': ['a']}, font_path='/no/such/font.ttf')
    with pytest.raises(tp.FontNotFoundError):
        tp.generate_table_pic(2, 1, LEGACY_TITLES, {'content': ['a']}, {'content': [['b']]}, font_path='/no/such/font.ttf')
    fake = tmp_path / 'fake.ttf'
    fake.write_bytes(b'not a font at all')
    with pytest.raises(tp.FontNotFoundError):
        tp.complex_table_pic(1, 1, TITLES, {'content': ['a']}, font_path=fake)


def test_unsupported_font_path_type_raises():
    for bad in (b'/tmp/x.ttf', io.BytesIO(b'abc'), 123):
        with pytest.raises(tp.FontError) as excinfo:
            tp.complex_table_pic(1, 1, TITLES, {'content': ['a']}, font_path=bad)
        assert type(excinfo.value) is tp.FontError


# ---------- cmap 解析 ----------

def test_read_codepoints_of_bundled_font():
    codepoints = font_module.read_codepoints((FONT_DIR / font_module.BUNDLED_FONT_NAME).read_bytes())
    assert {ord(c) for c in '表A1①㎡'} <= codepoints
    assert ord(KOREAN[0]) not in codepoints and 0x1F600 not in codepoints


def test_read_codepoints_returns_none_for_unparseable_data():
    assert font_module.read_codepoints(b'') is None
    assert font_module.read_codepoints(b'wOFF\x00\x01\x00\x00' + b'\x00' * 64) is None
    assert font_module.read_codepoints(b'ttcf\x00\x01\x00\x00' + b'\x00' * 16) is None


def test_read_codepoints_handles_font_collections():
    '''macOS 自带的 .ttc：face 0 是繁体 Heiti TC，face 1 是简体 Heiti SC。'''
    path = pathlib.Path('/System/Library/Fonts/STHeiti Light.ttc')
    if not path.is_file():
        pytest.skip('需要 macOS 系统字体')
    data = path.read_bytes()
    face_1 = font_module.read_codepoints(data, 1)
    assert ord('表') in face_1
    assert face_1 == font_module.codepoints(str(path), 1) != font_module.read_codepoints(data, 0)
    assert font_module.read_codepoints(data, 99) is None


# ---------- 显式 None 的处理 ----------

def _ink_outside_table(image):
    '''表格以外区域（标题、脚注所在处）的墨迹像素数。'''
    import numpy as np
    pixels = np.array(image.convert('RGB')).astype(int)
    white_rows = (pixels == 255).all(axis=2).any(axis=1)
    table_rows = np.where(white_rows)[0]
    mask = np.ones(pixels.shape[0], bool)
    mask[table_rows.min():table_rows.max() + 1] = False
    return int((pixels[mask].sum(axis=2) < 300).sum())


def test_explicit_none_font_path_in_title_and_footnote_means_default_font():
    '''与主参数一致：显式的 font_path=None 表示使用默认（内置）字体，而不是把 None 传给 Pillow。'''
    title = {'content': '标题', 'font_path': None, 'padding_b': 0}
    footnote = {'content': '脚注', 'font_path': None}
    with_none = tp.complex_table_pic(1, 1, [title], {'content': ['表格']}, footnote_list=[footnote])
    reference = tp.complex_table_pic(1, 1, [{'content': '标题', 'padding_b': 0}], {'content': ['表格']}, footnote_list=[{'content': '脚注'}])
    assert with_none.size == reference.size
    assert _ink_outside_table(with_none) == _ink_outside_table(reference) > 0


def test_explicit_none_cell_font_path_means_default_font():
    cells = {'content': [['表格', 'abc']], 'font_path': {'0-0': None}}
    assert tp.complex_table_pic(1, 2, TITLES, cells).size == tp.complex_table_pic(1, 2, TITLES, {'content': [['表格', 'abc']]}).size


# ---------- 渲染过程中复用字体对象与图标 ----------

ICON_CELLS = {'content': [['区域', '指标1', '指标2', '备注'], ['华东', '1,200', '96.5%', '正常'], ['华北', '1,100', '88.3%', '预警'], ['合计', '2,300', '92.4%', '达标']],
              'icon_config': {'1-1': 'arrow_up@#2a6e3f', '2-1': 'arrow_down@#c12c1f', '1-2': 'percent_96.5@#2a6e3f', '2-2': 'percent_88.3@#f39c12'}}
GRID_CELLS = {'content': [[f'{r},{c}' for c in range(8)] for r in range(20)]}
GRID_ICONS = {'content': GRID_CELLS['content'],
              'icon_config': {f'{r}-{c}': ['arrow_up@#2a6e3f', 'arrow_down@#c12c1f', 'circle_up@#f39c12'][(r + c) % 3] for r in range(1, 20) for c in range(8)}}


@pytest.fixture(autouse=True)
def _clear_render_caches():
    """渲染缓存是进程级的，逐个用例清空，保证计数与结果不受其他用例影响。"""
    font_module._font_object.cache_clear()
    main_module.__get_icon_image.cache_clear()
    yield
    font_module._font_object.cache_clear()
    main_module.__get_icon_image.cache_clear()


def _render_both(api, cells):
    if api == 'complex_table_pic':
        return tp.complex_table_pic(4, 4, TITLES, cells)
    return tp.generate_table_pic(4, 4, LEGACY_TITLES, {'content': ['h1', 'h2', 'h3', 'h4']}, {'content': [['a', 'b', 'c', 'd']] * 3})


@pytest.mark.parametrize('api', ['complex_table_pic', 'generate_table_pic'])
def test_reused_fonts_and_icons_do_not_change_pixels(monkeypatch, api):
    """同环境对比：关掉复用（每次重新加载字体、重新生成图标）与开启复用，输出必须逐像素一致。"""
    with monkeypatch.context() as patched:
        patched.setattr(main_module, 'load_font_cached', font_module.load_font)
        patched.setattr(main_module, '__get_icon_image', main_module.__get_icon_image.__wrapped__)
        reference = _render_both(api, ICON_CELLS).tobytes()
    assert _render_both(api, ICON_CELLS).tobytes() == reference


def test_one_font_object_per_font_size(monkeypatch):
    loads = []
    real = ImageFont.truetype
    monkeypatch.setattr(ImageFont, 'truetype', lambda *args, **kwargs: (loads.append(args), real(*args, **kwargs))[1])
    tp.complex_table_pic(20, 8, TITLES, GRID_CELLS)      # 160 个单元格：标题 40 号、单元格 20 号
    assert {size for _, size, *_ in loads} == {20, 40}
    assert len(loads) <= 3                                # 此前为每个单元格加载两次，共 320 次


def test_one_icon_per_config_and_size():
    tp.complex_table_pic(20, 8, TITLES, GRID_ICONS)      # 152 个图标格，3 种图标
    assert main_module.__get_icon_image.cache_info().currsize == 3


def test_font_object_cache_reuses_and_reloads_on_change(tmp_path, latin_only_font):
    font_file = tmp_path / 'copy.ttf'
    font_file.write_bytes(latin_only_font.read_bytes())
    first = font_module.load_font_cached(font_file, 20)
    assert font_module.load_font_cached(str(font_file), 20) is first
    assert font_module.load_font_cached(font_file, 30) is not first
    stat = font_file.stat()
    os.utime(font_file, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))   # 模拟字体文件被替换
    assert font_module.load_font_cached(font_file, 20) is not first


def test_font_object_cache_is_bounded_and_public_api_stays_uncached():
    assert font_module._font_object.cache_info().maxsize <= 128
    assert tp.main.get_font(None, 20) is not tp.main.get_font(None, 20)
    path = font_module.bundled_font_path()
    assert font_module.load_font(path, 20) is not font_module.load_font(path, 20)


# ---------- 文字排版引擎 ----------

@pytest.fixture(params=[tp.complex_table_pic, tp.generate_table_pic])
def render_table(request):
    footnotes = [{'content': '脚注', 'font_size': 16}]
    if request.param is tp.complex_table_pic:
        return partial(tp.complex_table_pic, 2, 1, TITLES, {'content': ['列', 'AV']}, footnote_list=footnotes)
    return partial(tp.generate_table_pic, 2, 1, LEGACY_TITLES, {'content': ['列']},
                   {'content': [['AV']]}, footnote_list=footnotes)


@pytest.fixture
def font_layouts(monkeypatch):
    '''记录每次传给 Pillow 的引擎和字体对象实际使用的引擎。'''
    layouts = []
    truetype = ImageFont.truetype

    def record(*args, **kwargs):
        font = truetype(*args, **kwargs)
        layouts.append((kwargs['layout_engine'], font.layout_engine))
        return font

    monkeypatch.setattr(ImageFont, 'truetype', record)
    return layouts


def test_default_layout_engine_is_basic(render_table, font_layouts):
    parameter = inspect.signature(render_table.func).parameters['layout_engine']
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
    assert parameter.default == 'basic'
    render_table()
    assert main_module.get_font().layout_engine == BASIC
    assert set(font_layouts) == {(BASIC, BASIC)}


def test_raqm_layout_engine_requires_pillow_support(render_table, font_layouts):
    if features.check('raqm'):
        render_table(layout_engine='raqm')
        assert set(font_layouts) == {(RAQM, RAQM)}
    else:
        with pytest.raises(ValueError, match='Pillow.*不支持.*raqm'):
            render_table(layout_engine='raqm')
        assert not font_layouts


@pytest.mark.parametrize('name', ['auto', None])
def test_render_rejects_invalid_layout_engine(render_table, name):
    with pytest.raises(ValueError, match='layout_engine.*basic.*raqm'):
        render_table(layout_engine=name)


def test_layout_engine_scope_rejects_unknown_name():
    with pytest.raises(ValueError, match='layout_engine.*auto'):
        with font_module.layout_engine_scope('auto'):
            pass


def test_layout_engine_scope_restores_pillow_default_and_outer_engine(font_layouts):
    path = font_module.bundled_font_path()
    with font_module.layout_engine_scope(None):
        font_module.load_font(path, 20)
        with pytest.raises(RuntimeError, match='中断渲染'):
            with font_module.layout_engine_scope('basic'):
                font_module.load_font_cached(path, 20)
                raise RuntimeError('中断渲染')
        font_module.load_font_cached(path, 20)
    font_module.load_font(path, 20)
    pillow_default = RAQM if features.check('raqm') else BASIC
    assert font_layouts == [(None, pillow_default), (BASIC, BASIC), (None, pillow_default), (BASIC, BASIC)]


@pytest.mark.skipif(not features.check('raqm'), reason='切换两种引擎需要 Pillow 支持 raqm')
def test_render_cache_separates_layout_engines(render_table, monkeypatch):
    fonts = []

    def record(*args, **kwargs):
        font = font_module.load_font_cached(*args, **kwargs)
        fonts.append(font)
        return font

    monkeypatch.setattr(main_module, 'load_font_cached', record)
    first_fonts = []
    for name, engine in [('basic', BASIC), ('raqm', RAQM), ('basic', BASIC)]:
        fonts.clear()
        render_table(layout_engine=name)
        assert {font.layout_engine for font in fonts} == {engine}
        first_fonts.append(fonts[0])
    first_basic, raqm, second_basic = first_fonts
    assert first_basic is not raqm
    assert first_basic is second_basic
