<!--
 * @Author: xinyan
 * @Date: 2023-06-16 15:32:25
 * @LastEditors: xinyan
 * @LastEditTime: 2023-06-16 15:33:40
 * @Description: file content
-->
# TablePic

Generate a picture of a table with [Pillow](https://python-pillow.org): titles, footnotes, merged cells,
per-cell styling and indicator icons. Similar to matplotlib's table, with far more customisation.

![tablepic example](https://raw.githubusercontent.com/slash-xin/tablepic/master/pic/demo_v0.3.0_default_font.png)

## Install

```shell
pip install tablepic
```

Requires Python 3.9+. A CJK font (Noto Sans SC, GBK subset, OFL 1.1) is bundled, so Chinese and English tables
render out of the box, with identical output on Windows, macOS, Linux and font-less containers.

## Quick start

```python
import tablepic as tp

title_list = [{'content': '各区域数据统计 Regional sales'}]
cell_dict = {
    'content': [['区域', '销售额', '同比'], ['华东', '1,200', '+12.5%'], ['华南', '1,520', '+15.0%']],
    'back_color': {'r0': '#2e59a7'},   # header row background
    'fore_color': {'r0': '#FFFFFF'},   # header row text colour
}
img = tp.complex_table_pic(3, 3, title_list, cell_dict, img_path='table.png')
```

- **Custom font**: pass `font_path='/path/to/font.ttf'` (or a `pathlib.Path`); `.ttc` files use the first face.
- **Missing glyphs**: the bundled font covers Chinese, English and common symbols only. Any character the font
  does not contain (Korean, emoji, ...) raises `tablepic.MissingGlyphError`; supply a font that contains them.
- `tablepic.FontNotFoundError` is raised when a font file does not exist or cannot be loaded.

## Documentation

The full documentation (Chinese) lives in the [README on GitHub](https://github.com/slash-xin/tablepic#readme).

# LICENSE

MIT, see [LICENSE](https://github.com/slash-xin/tablepic/blob/master/LICENSE).
The bundled font Noto Sans SC is licensed under the SIL Open Font License 1.1
(`tablepic/fonts/OFL.txt`).
