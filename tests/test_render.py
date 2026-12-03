'''表格渲染与图片保存的测试。'''
from importlib.resources import files
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageColor, ImageDraw

from tablepic import main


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
    (' PERCENT_50 @#f00', 'percent_50@#f00'),
])
def test_icon_name_renders_identical_pixels(config, canonical):
    actual = __render_icon(config)
    expected = __render_icon(canonical)
    assert actual.size == expected.size
    assert actual.mode == expected.mode
    assert actual.tobytes() == expected.tobytes()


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


def __assert_grid_scan(image, points, cell_spans, line_width, padding):
    '''逐像素核对整条扫描线，包括画布留白、两侧外框和格间线。'''
    spans = [('white', padding), ('purple', line_width)]
    for color, length in cell_spans:
        spans.extend([(color, length), ('purple', line_width)])
    spans.append(('white', padding))
    expected = []
    for color, length in spans:
        expected.extend([ImageColor.getcolor(color, 'RGBA')] * length)
    assert sample_pixels(image, points) == expected


@pytest.mark.parametrize('line_width', [0, 1, 3])
@pytest.mark.parametrize('padding', [0, 5])
@pytest.mark.parametrize('merged', [False, True], ids=['plain', 'merged'])
def test_grid_line_width(monkeypatch, line_width, padding, merged):
    rectangles, _ = record_draw(monkeypatch)
    cells = {
        'content': [['A', 'B'], ['C', 'D']], 'font_size': 12,
        'back_color': {'0-0': 'red', '0-1': 'green', '1-0': 'blue', '1-1': 'gold'},
    }
    image = main.complex_table_pic(
        2, 2, [], cells, col_width_dict={0: 60, 1: 75}, row_height_dict={0: 42, 1: 50},
        cell_merge_dict={'0-0': [0, 1]} if merged else {}, table_padding=padding,
        table_line_width=line_width, table_line_color='purple', pic_bk_color='white',
    )
    # 两列共 135 像素，两行共 92 像素。无论是否合并，画布尺寸都沿用原布局。
    assert image.size == (135 + 3 * line_width + 2 * padding, 92 + 3 * line_width + 2 * padding)
    rect_by_color = {color: xy for xy, color in rectangles}
    # 从格子左上角向内取一个像素，离开居中的文字。
    top = [('red', 135 + line_width)] if merged else [('red', 60), ('green', 75)]
    for spans in (top, [('blue', 60), ('gold', 75)]):
        y = rect_by_color[spans[0][0]][1] + 1
        __assert_grid_scan(image, ((x, y) for x in range(image.width)), spans, line_width, padding)
    for upper, lower in [('red', 'blue'), ('red' if merged else 'green', 'gold')]:
        x = rect_by_color[lower][0] + 1
        __assert_grid_scan(image, ((x, y) for y in range(image.height)),
                           [(upper, 42), (lower, 50)], line_width, padding)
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
