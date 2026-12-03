'''表格渲染与图片保存的测试。'''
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
