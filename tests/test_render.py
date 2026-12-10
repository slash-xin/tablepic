'''表格渲染与图片保存的测试。'''
from importlib.resources import files
import math
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFont

from tablepic import main
from tablepic.font import bundled_font_path
from test_font import latin_only_font as latin_only_font


def record_draw(monkeypatch):
    '''记录矩形的坐标、填充色和文字的坐标、内容，同时照常绘图。'''
    rectangles = []
    texts = []

    class RecordingDraw(ImageDraw.ImageDraw):
        def rectangle(self, xy, fill=None, *args, **kwargs):
            rectangles.append((tuple(xy), fill))
            return super().rectangle(xy, fill, *args, **kwargs)

        def text(self, xy, text, *args, **kwargs):
            texts.append((tuple(xy), text))
            return super().text(xy, text, *args, **kwargs)

    monkeypatch.setattr(main, 'ImageDraw', SimpleNamespace(Draw=RecordingDraw))
    return rectangles, texts


def sample_pixels(image, points):
    '''按给定的坐标顺序采样，保留图像原有的颜色通道。'''
    return [image.getpixel(point) for point in points]


def __corner_pixels(image):
    right, bottom = image.width - 1, image.height - 1
    return sample_pixels(image, [(0, 0), (right, 0), (0, bottom), (right, bottom)])


@pytest.mark.parametrize(('filename', 'path_type'), [
    ('x.jpg', str), ('X.JPG', str), ('x.jpeg', str), ('path.jpg', Path),
])
def test_save_transparent_table_as_jpeg(tmp_path, filename, path_type):
    path = path_type(tmp_path / filename)
    cells = {'content': ['A']}
    reference = main.complex_table_pic(1, 1, [], cells, pic_bk_color='#00000000')
    main.complex_table_pic(1, 1, [], cells, pic_bk_color='#00000000', img_path=path)

    with Image.open(path) as saved:
        assert saved.format == 'JPEG'
        assert saved.mode == 'RGB'
        assert saved.size == reference.size
        assert __corner_pixels(saved) == [(255, 255, 255)] * 4


def test_save_transparent_table_as_png(tmp_path):
    path = tmp_path / 'x.png'
    main.complex_table_pic(1, 1, [], {'content': ['A']}, pic_bk_color='#00000000', img_path=path)

    with Image.open(path) as saved:
        assert saved.format == 'PNG'
        assert saved.mode == 'RGBA'
        assert [pixel[3] for pixel in __corner_pixels(saved)] == [0] * 4


def __render_icon(config):
    return main.complex_table_pic(1, 1, [], {'content': ['A'], 'icon_config': config})


@pytest.mark.parametrize(('config', 'canonical'), [
    ('cicle_neutral@#f00', 'circle_neutral@#f00'),
    (' CICLE_NEUTRAL @#f00', 'circle_neutral@#ff0000'),
    ('arrow_up@ #f00 ', 'arrow_up@#f00'),
    (' PERCENT_50 @#f00', 'percent_50@#f00'),
    ('percent_50@ #f00 ', 'percent_50@#f00'),
    ('percent_3_6@#f00', 'percent_3@#f00'),
])
def test_icon_name_renders_identical_pixels(config, canonical):
    actual = __render_icon(config)
    expected = __render_icon(canonical)
    assert actual.size == expected.size
    assert actual.mode == expected.mode
    assert actual.tobytes() == expected.tobytes()


def test_percent_icon_colors_and_transparency():
    icon = main.__generate_percent_icon(0.5, '#c03070', (40, 40))

    assert [pixel[3] for pixel in __corner_pixels(icon)] == [0] * 4
    assert sample_pixels(icon, [(10, 20), (30, 20)]) == [
        (255, 255, 255, 255), (192, 48, 112, 255),
    ]


def test_percent_icon_corners_show_cell_background():
    background = '#326498'
    cells = {'content': [''], 'back_color': background, 'icon_config': 'percent_50@#c03070'}
    image = main.complex_table_pic(1, 1, [], cells, row_height_dict={0: 60}, col_width_dict={0: 80},
                                   table_padding=0, table_line_width=0)

    # 整张图只有单元格底色和图标，用色差定位实际绘出的图标。
    plain = Image.new('RGB', image.size, background)
    bounds = ImageChops.difference(image.convert('RGB'), plain).getbbox()
    assert bounds is not None
    icon_region = image.crop(bounds)
    assert icon_region.size == (40, 40)
    assert __corner_pixels(icon_region) == [ImageColor.getcolor(background, 'RGBA')] * 4


def test_circle_neutral_packaged_asset():
    assets = files('tablepic').joinpath('assets')
    assert assets.joinpath('circle_neutral.png').is_file()
    assert not assets.joinpath('cicle_neutral.png').is_file()


def test_unknown_icon_lists_available_names():
    with pytest.raises(ValueError, match='arrow_up') as error:
        __render_icon('unknown_icon@#f00')

    message = str(error.value)
    for asset in files('tablepic').joinpath('assets').iterdir():
        if asset.name.endswith('.png'):
            assert asset.name[:-4] in message
    assert 'percent' in message


@pytest.mark.parametrize('name', ['../assets/arrow_up', 'sub/arrow_up', r'..\assets\arrow_up'])
def test_icon_name_rejects_path_separators(name):
    with pytest.raises(ValueError, match='未知图标'):
        __render_icon(f'{name}@#f00')


@pytest.mark.parametrize(('config', 'expected_message'), [
    ('arrow_up', '名称@颜色'),
    ('@#f00', '图标名不能为空'),
    ('arrow_up@', '图标颜色不能为空'),
    (' PERCENT_oops @#f00', 'percent_<数值>'),
    ('percent_@#f00', 'percent_<数值>'),
    ('percent_nan@#f00', '有限数值'),
    ('percent_inf@#f00', '有限数值'),
])
def test_invalid_icon_reports_reason_and_original_value(config, expected_message):
    with pytest.raises(ValueError) as error:
        __render_icon(config)
    message = str(error.value)
    assert expected_message in message and config in message


def test_small_row_renders_one_pixel_icon():
    cells = {'content': ['A'], 'font_size': 8, 'padding_v': 0, 'icon_config': 'arrow_up@#f00'}
    image = main.complex_table_pic(1, 1, [], cells)

    # 只有图标含红色，统计它在最终图像中实际占用的像素数。
    colors = image.getcolors(image.width * image.height)
    assert sum(count for count, (red, green, blue, _) in colors if red > max(green, blue)) == 1


def test_icon_on_short_content_preserves_column_width():
    cells = {'content': ['A'], 'font_size': 8, 'padding_v': 0}
    # 固定行高使图标可正常缩放，单列表的图宽差只取决于该列的宽度。
    plain = main.complex_table_pic(1, 1, [], cells, row_height_dict={0: 40})
    with_icon = main.complex_table_pic(1, 1, [], {**cells, 'icon_config': 'arrow_up@#f00'},
                                       row_height_dict={0: 40})

    assert with_icon.width >= plain.width


def test_icon_adds_its_size_to_column_width():
    cells = {'content': ['A']}
    layout = {'table_padding': 0, 'table_line_width': 0}
    plain = main.complex_table_pic(1, 1, [], cells, **layout)
    with_icon = main.complex_table_pic(1, 1, [], {**cells, 'icon_config': 'arrow_up@#f00'}, **layout)

    # 无留白和边线时，画布尺寸就是唯一单元格的宽高。
    icon_size = plain.height - 20
    assert with_icon.width - plain.width == icon_size > 0


def __assert_grid_scan(image, points, cell_spans, line_width, padding_before, padding_after):
    '''逐像素核对整条扫描线，包括画布留白、两侧外框和格间线。'''
    spans = [('white', padding_before), ('purple', line_width)]
    for color, length in cell_spans:
        spans.extend([(color, length), ('purple', line_width)])
    spans.append(('white', padding_after))
    expected = []
    for color, length in spans:
        expected.extend([ImageColor.getcolor(color, 'RGBA')] * length)
    assert sample_pixels(image, points) == expected


@pytest.mark.parametrize('line_width', [0, 1, 3])
@pytest.mark.parametrize(('padding', 'pad_h', 'pad_t', 'pad_b'), [
    (0, 0, 0, 0), (5, 5, 5, 5), ({'padding_h': 0, 'padding_t': 5}, 0, 5, 30),
], ids=['zero-padding', 'uniform-padding', 'asymmetric-padding'])
@pytest.mark.parametrize('merged', [False, True], ids=['plain', 'merged'])
def test_grid_line_width(monkeypatch, line_width, padding, pad_h, pad_t, pad_b, merged):
    rectangles, _ = record_draw(monkeypatch)
    cells = {
        'content': [['A', 'B'], ['C', 'D']], 'font_size': 12,
        'back_color': {'0-0': 'red', '1-0': 'blue', '1-1': 'gold'},
    }
    if not merged:
        cells['back_color']['0-1'] = 'green'
    image = main.complex_table_pic(
        2, 2, [], cells, col_width_dict={0: 60, 1: 75}, row_height_dict={0: 42, 1: 50},
        cell_merge_dict={'0-0': [0, 1]} if merged else {}, table_padding=padding,
        table_line_width=line_width, table_line_color='purple', pic_bk_color='white',
    )
    # 两列共 135 像素，两行共 92 像素。无论是否合并，画布尺寸都沿用原布局。
    assert image.size == (135 + 3 * line_width + 2 * pad_h, 92 + 3 * line_width + pad_t + pad_b)
    rect_by_color = {color: xy for xy, color in rectangles}
    # 画布会裁掉越界的绘制，单独核对底矩形的闭区间坐标。
    assert rect_by_color['purple'] == (pad_h, pad_t, image.width - pad_h - 1, image.height - pad_b - 1)
    # 从格子左上角向内取一个像素，离开居中的文字。
    top = [('red', 135 + line_width)] if merged else [('red', 60), ('green', 75)]
    for spans in (top, [('blue', 60), ('gold', 75)]):
        y = rect_by_color[spans[0][0]][1] + 1
        __assert_grid_scan(image, ((x, y) for x in range(image.width)), spans, line_width, pad_h, pad_h)
    for upper, lower in [('red', 'blue'), ('red' if merged else 'green', 'gold')]:
        x = rect_by_color[lower][0] + 1
        __assert_grid_scan(image, ((x, y) for y in range(image.height)),
                           [(upper, 42), (lower, 50)], line_width, pad_t, pad_b)
    if line_width == 0:
        assert ImageColor.getcolor('purple', 'RGBA') not in {
            color for count, color in image.getcolors(image.width * image.height)
        }


def test_zero_width_cell_preserves_next_cell(monkeypatch):
    rectangles, texts = record_draw(monkeypatch)
    cells = {'content': ['', 'B'], 'padding_h': 0, 'back_color': {0: 'red', 1: 'blue'}}
    image = main.complex_table_pic(1, 2, [], cells, table_line_color='purple')

    assert [color for xy, color in rectangles] == ['purple', 'blue']
    (left, top, right, bottom), _ = rectangles[-1]
    assert image.getpixel((left, top)) == ImageColor.getcolor('blue', 'RGBA')
    [(x, y)] = [xy for xy, text in texts if text == 'B']
    assert left <= x <= right and top <= y <= bottom


def test_zero_width_table_skips_fills(monkeypatch):
    rectangles, _ = record_draw(monkeypatch)
    image = main.complex_table_pic(1, 1, [], {'content': [''], 'padding_h': 0},
                                   table_line_width=0, table_padding=5, pic_bk_color='white')

    assert not rectangles
    assert image.getcolors() == [(image.width * image.height, ImageColor.getcolor('white', 'RGBA'))]


def __render_text_cell(content, **style):
    '''去掉边线和垂直留白，让图片高度等于文字块高度。'''
    cells = {'content': [content], 'font_size': 24, 'padding_v': 0, **style}
    return main.complex_table_pic(1, 1, [], cells, table_padding=0, table_line_width=0)


def test_middle_blank_line_adds_reference_height_and_spacing():
    font = ImageFont.truetype(bundled_font_path(), 24)
    _, top, _, bottom = font.getbbox('a')
    margin_rate = 0.3
    before = __render_text_cell('a\nb', newline_margin_rate=margin_rate)
    after = __render_text_cell('a\n\nb', newline_margin_rate=margin_rate)
    assert after.height - before.height == __render_text_cell('国').height + math.ceil((bottom - top) * margin_rate)


@pytest.mark.parametrize('lines', [('', 'a', 'b'), ('a', '', 'b'), ('a', 'b', '')],
                         ids=['leading', 'middle', 'trailing'])
def test_blank_line_positions_match_reference_character(monkeypatch, lines):
    _, texts = record_draw(monkeypatch)
    reference = __render_text_cell('\n'.join(line or '国' for line in lines))
    reference_y = [xy[1] for xy, text in texts]
    texts.clear()
    actual = __render_text_cell('\n'.join(lines))
    assert actual.height == reference.height
    assert [xy[1] for xy, text in texts] == reference_y


@pytest.mark.parametrize('blank', ['', '   '])
def test_blank_row_uses_reference_height_and_zero_text_width(blank):
    blank_cell = __render_text_cell(blank, padding_h=7)
    assert blank_cell.height == __render_text_cell('国').height
    assert blank_cell.width == 14


def test_blank_row_sets_icon_size_in_another_row():
    cells = {'content': ['', 'a\nb'], 'font_size': 24, 'padding_v': 10, 'icon_config': {1: 'percent_100@#f00'}}
    image = main.complex_table_pic(2, 1, [], cells)
    # 白底和黑字的红绿通道相等，二者之差只留下填满圆的红色图标。
    left, top, right, bottom = ImageChops.subtract(image.getchannel('R'), image.getchannel('G')).getbbox()
    expected_size = __render_text_cell('国', padding_v=10).height - 20
    assert right - left == bottom - top == expected_size


def test_blank_rows_use_each_font_path(latin_only_font, monkeypatch):
    rectangles, _ = record_draw(monkeypatch)
    cells = {'content': ['', ''], 'font_size': 24, 'font_path': {1: str(latin_only_font)}, 'padding_v': 0}
    main.complex_table_pic(2, 1, [], cells)
    heights = [bottom - top + 1 for (left, top, right, bottom), color in rectangles[1:]]
    expected = []
    for path, reference in [(bundled_font_path(), '国'), (str(latin_only_font), 'A')]:
        _, top, _, bottom = ImageFont.truetype(path, 24).getbbox(reference)
        expected.append(bottom - top)
    assert heights == expected


@pytest.mark.parametrize(('coverage', 'reference'), [({ord('g')}, 'g'), (set(), None), (None, None)])
def test_blank_row_falls_back_to_remaining_glyph_or_font_metrics(monkeypatch, coverage, reference):
    monkeypatch.setattr(main, 'codepoints', lambda path: coverage)
    font = ImageFont.truetype(bundled_font_path(), 24)
    _, texts = record_draw(monkeypatch)
    image = __render_text_cell('')
    if reference:
        _, top, _, bottom = font.getbbox(reference)
        expected_height, expected_offset = bottom - top, -top
    else:
        expected_height, expected_offset = sum(font.getmetrics()), 0
    assert image.height == expected_height
    assert [xy[1] for xy, text in texts] == [expected_offset]


def test_reference_height_measured_once_per_size_in_each_render(monkeypatch):
    measured_sizes = []
    getbbox = ImageFont.FreeTypeFont.getbbox

    def record_bbox(font, text, *args, **kwargs):
        if text == '国':
            measured_sizes.append(font.size)
        return getbbox(font, text, *args, **kwargs)

    monkeypatch.setattr(ImageFont.FreeTypeFont, 'getbbox', record_bbox)
    cells = {'content': ['\n', '', '', ' '], 'font_size': {'r0': 20, 'r1': 28}}
    for _ in range(2):
        measured_sizes.clear()
        main.complex_table_pic(2, 2, [], cells)
        assert sorted(measured_sizes) == [20, 28]
