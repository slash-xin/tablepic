'''表格渲染与图片保存的测试。'''
from importlib.resources import files
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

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
