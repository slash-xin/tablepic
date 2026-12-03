'''渲染测试共用的绘图记录与像素采样。'''
from types import SimpleNamespace

from PIL import ImageDraw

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
