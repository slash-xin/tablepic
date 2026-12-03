'''旧 API 的数据合并、样式与坐标测试。'''
from contextlib import contextmanager
import math
import random
import warnings

import pytest
from PIL import Image, ImageChops, ImageColor, ImageDraw

from tablepic import main
from tablepic.validation import TablePicWarning
from test_render import record_draw, sample_pixels


@contextmanager
def no_warnings():
    '''将 UserWarning 及其子类（包括 TablePicWarning）作为异常处理。'''
    with warnings.catch_warnings():
        warnings.simplefilter('error', UserWarning)
        yield


def test_reusing_title_as_footnote_matches_fresh_footnote():
    shared = {'content': '同一段文字'}
    fresh = shared.copy()
    header, data = {'content': ['A']}, {'content': []}

    main.generate_table_pic(1, 1, [shared], header, data)
    actual = main.generate_table_pic(1, 1, [], header, data, footnote_list=[shared])
    expected = main.generate_table_pic(1, 1, [], header, data, footnote_list=[fresh])

    assert actual.size == expected.size
    assert actual.tobytes() == expected.tobytes()


def test_title_and_footnote_inputs_are_preserved():
    title = {'content': '标题', 'align': 'left'}
    footnote = {'content': '脚注', 'font_size': 18}
    original_title, original_footnote = title.copy(), footnote.copy()

    main.generate_table_pic(1, 1, [title], {'content': ['A']}, {'content': []}, footnote_list=[footnote])

    assert title == original_title
    assert footnote == original_footnote


def __check_grid(monkeypatch, rows, cols, header_rows, merges, full_rows=(), title=''):
    '''从物理网格构造输入，并独立核对每个可见锚点的矩形、文字和实际底色。'''
    rectangles, texts = record_draw(monkeypatch)
    covered = {
        (r, c) for (i, j), (down, right) in merges.items()
        for r in range(i, i + down + 1) for c in range(j, j + right + 1)
        if (r, c) != (i, j)
    }
    labels = {(i, j): f'R{i}C{j}' for i in range(rows) for j in range(cols) if (i, j) not in covered}
    header_coords = [(i, j) for i, j in labels if i < header_rows]
    header_colors = ['#ade8f4', '#ffe66d', '#e4c1f9', '#ffadad', '#b5e48c']
    data_colors = ['#0081a7', '#ffb703', '#9d4edd', '#e76f51', '#2a9d8f']
    header = {
        'content': [labels[coord] for coord in header_coords], 'font_size': 14,
        'bk_color': {index: header_colors[j] for index, (i, j) in enumerate(header_coords)},
    }
    data_rows = []
    for i in range(header_rows, rows):
        if i in full_rows:
            data_rows.append([labels.get((i, j), '서울' if j % 2 else None) for j in range(cols)])
        else:
            data_rows.append([labels[i, j] for j in range(cols) if (i, j) in labels])
    data_coords = {(i - header_rows, j) for i, j in labels if i >= header_rows}
    align = {'r1': 'left'} if any(i == 1 for i, j in data_coords) else {}
    if (1, 2) in data_coords:
        align['1-2'] = 'right'
    data = {
        'content': data_rows, 'font_size': 14, 'align': align,
        'bk_color': {f'c{j}': data_colors[j] for i, j in data_coords},
    }
    titles = [{'content': title, 'height': 52}] if title else []
    width, height, gap, margin = 72, 54, 3, 20
    with no_warnings():
        image = main.generate_table_pic(
            rows, cols, titles, header, data, cell_width=width, cell_height=height, table_margin=margin,
            cell_merge_dict={f'{i}-{j}': span for (i, j), span in merges.items()},
        )

    table, cells = rectangles[0][0], dict(rectangles[1:])
    left, top = table[0] + gap, 52 if title else 0
    if title:
        assert left > margin
    else:
        assert left == margin
    assert len(rectangles) == len(labels) + 1
    positions = {label: xy for xy, label in texts}
    expected_labels = set(labels.values()) | ({title} if title else set())
    assert len(texts) == len(expected_labels) and set(positions) == expected_labels

    for (i, j), label in labels.items():
        down, right = merges.get((i, j), (0, 0))
        x0, y0 = left + j * (width + gap), top + i * (height + gap)
        x1, y1 = x0 + width + right * (width + gap), y0 + height + down * (height + gap)
        color = header_colors[j] if i < header_rows else data_colors[j]
        assert cells[x0, y0, x1, y1] == color
        assert sample_pixels(image, [(x0 + 1, y0 + 1), (x1 - 1, y1 - 1)]) == [ImageColor.getrgb(color)] * 2
        x, y = positions[label]
        assert x0 <= x <= x1 and y0 <= y <= y1
        if i == header_rows + 1:
            if j == 2:
                assert x1 - x - main.get_font(font_size=14).getbbox(label)[2] == 5
            else:
                assert x - x0 == 5


@pytest.mark.parametrize(('header_rows', 'merges', 'full_rows', 'title'), [
    (1, {(1, 0): (0, 2)}, (), ''),
    (1, {(1, 0): (0, 2)}, (1,), ''),
    (1, {(1, 1): (1, 0)}, (), ''),
    (1, {(1, 0): (1, 3)}, (), ''),
    (1, {(1, 0): (1, 3)}, (2,), ''),
    (2, {(0, 0): (1, 0), (1, 1): (1, 1)}, (2,), ''),
    (1, {(1, 0): (0, 2)}, (), 'Wide title ' * 12),
    (0, {(0, 0): (0, 1)}, (), ''),
    (4, {(0, 1): (2, 1)}, (), ''),
], ids=['compact', 'full-with-placeholders', 'vertical', 'empty-covered-row', 'full-covered-row',
        'header-crosses-into-data', 'shifted-table', 'no-header', 'no-data'])
def test_merged_grid_positions_and_colors(monkeypatch, header_rows, merges, full_rows, title):
    __check_grid(monkeypatch, 4, 4, header_rows, merges, full_rows, title)


def test_random_disjoint_merges(monkeypatch):
    rng = random.Random(406)
    for _ in range(20):
        rows, cols = rng.randint(2, 5), rng.randint(2, 5)
        occupied, merges = set(), {}
        for _ in range(rows * cols):
            i, j = rng.randrange(rows), rng.randrange(cols)
            down, right = rng.randrange(rows - i), rng.randrange(cols - j)
            area = {(r, c) for r in range(i, i + down + 1) for c in range(j, j + right + 1)}
            if len(area) > 1 and area.isdisjoint(occupied):
                merges[i, j] = (down, right)
                occupied.update(area)
        header_rows = rng.randrange(rows + 1)
        full_rows = {i for i in range(header_rows, rows) if rng.randrange(2)}
        __check_grid(monkeypatch, rows, cols, header_rows, merges, full_rows)


def test_header_count_uses_visible_anchors():
    def render(headers):
        return main.generate_table_pic(3, 3, [], {'content': headers}, {'content': [['D', 'E', 'F']]},
                                       cell_merge_dict={'0-0': [1, 1]})

    with pytest.raises(ValueError, match=r'1\s*[-,，]\s*2'):
        render(['A', 'B'])
    with no_warnings():
        expected = render(['A', 'B', ''])
    with pytest.warns(TablePicWarning, match='header_dict') as caught:
        actual = render(['A', 'B', '', '서울'])
    assert len(caught) == 1
    assert actual.size == expected.size and actual.tobytes() == expected.tobytes()


def test_public_coordinates_return_visible_rectangles_and_table_bounds():
    rectangles, table = main.generate_table_rec_coord(
        2, 3, [11, 17], 4, 30, 20, {1: 40}, {1: 28}, {'0-1': [1, 1]},
    )
    assert rectangles == [[11, 17, 41, 37], [45, 17, 119, 69], [11, 41, 41, 69]]
    assert table == [7, 13, 123, 73]


def test_merged_edge_preserves_fractional_widths():
    # 先合计列宽再加内间距，旧坐标公式的右边缘恰好是整数像素。
    rectangles, _ = main.generate_table_rec_coord(
        1, 4, [20, 0], col_width_dict=dict(enumerate([13.1, 14.2, 16.4, 15.3])),
        cell_merge_dict={'0-0': [0, 3]},
    )
    assert rectangles == [[20, 0, 88, 50]]


def test_compact_row_measures_physical_column_and_font(monkeypatch):
    rectangles, _ = record_draw(monkeypatch)
    long_text = 'W' * 10
    with no_warnings():
        main.generate_table_pic(2, 3, [], {'content': ['A', 'B', 'C']},
                                {'content': [['x', long_text]], 'font_size': {'c2': 60}},
                                cell_merge_dict={'1-0': [0, 1]}, cell_width=80, cell_height=48)
    _, _, width, height = main.get_font(font_size=60).getbbox(long_text)
    header_widths = [xy[2] - xy[0] for xy, _ in rectangles[1:4]]
    assert header_widths == [80, 80, width + 20]
    data_rect = rectangles[-1][0]
    assert data_rect[3] - data_rect[1] == height + 20


@pytest.mark.parametrize('section', ['data', 'header'])
def test_merged_size_distributes_shortfall_after_internal_gap(monkeypatch, section):
    rectangles, _ = record_draw(monkeypatch)
    if section == 'header':
        header = {'content': ['WWW', 'I', 'I'], 'font_size': {0: 140, 1: 20, 2: 32}}
        data = {'content': [['I', 'M', 'I']]}
    else:
        header = {'content': []}
        data = {'content': [['WWW', 'I'], ['I'], ['I', 'M', 'I']], 'font_size': {'0-0': 140, '1-2': 32}}
    with no_warnings():
        main.generate_table_pic(3, 3, [], header, data, cell_merge_dict={'0-0': [1, 1]},
                                cell_width=1, cell_height=1)

    def measure(label, size):
        width, height = main.get_font(font_size=size).getbbox(label)[2:]
        return width + 20, height + 20

    # 最下方一行确定前两列原有的不同宽度，最右侧一列确定前两行原有的不同高度。
    w0, h0 = measure('I', 20)
    w1, h_m = measure('M', 20)
    w2, h1 = measure('I', 32)
    h2 = max(h0, h_m)
    assert w1 > w0 and h1 > h0
    need_w, need_h = measure('WWW', 140)
    add_w, add_h = math.ceil((need_w - w0 - w1 - 3) / 2), math.ceil((need_h - h0 - h1 - 3) / 2)
    assert add_w > 0 and add_h > 0
    w0, w1 = w0 + add_w, w1 + add_w
    h0, h1 = h0 + add_h, h1 + add_h
    dimensions = [(xy[2] - xy[0], xy[3] - xy[1]) for xy, _ in rectangles[1:]]
    assert dimensions == [(w0 + w1 + 3, h0 + h1 + 3), (w2, h0), (w2, h1),
                          (w0, h2), (w1, h2), (w2, h2)]


def test_merged_size_warning_respects_user_widths():
    content = 'ABC'
    required = main.get_font(font_size=20).getbbox(content)[2] + 20

    def render(second_width):
        return main.generate_table_pic(
            1, 2, [], {'content': []}, {'content': [[content]]}, cell_merge_dict={'0-0': [0, 1]},
            col_width_dict={0: 10, 1: second_width},
        )

    # 第一列很窄，整段宽度连同 3 像素内间距恰好容纳内容时无需告警。
    with no_warnings():
        fits = render(required - 10 - 3)
    with pytest.warns(TablePicWarning, match='列宽') as caught:
        narrow = render(required - 10 - 3 - 1)
    assert len(caught) == 1
    assert narrow.width == fits.width - 1


def __text_ink(image, background):
    '''以底色为基准提取墨迹，保留文字边缘的抗锯齿像素。'''
    return ImageChops.difference(image, Image.new(image.mode, image.size, background))


@pytest.mark.parametrize('section', ['header', 'data'])
@pytest.mark.parametrize('align', ['left', 'center', 'right'])
def test_multiline_ink_position_and_line_alignment(monkeypatch, section, align):
    rectangles, _ = record_draw(monkeypatch)
    # j 的墨迹超出绘制原点左侧，两行长短不同，可同时检验块的偏移和块内对齐。
    content = 'j中8A\njg'
    background, foreground = '#263850', '#ffd56b'
    style = {'font_size': 26, 'align': align, 'bk_color': background, 'fore_color': foreground}
    header = dict(style, content=[content]) if section == 'header' else {'content': []}
    data = dict(style, content=[[content]]) if section == 'data' else {'content': []}
    with no_warnings():
        image = main.generate_table_pic(1, 1, [], header, data, cell_width=140, cell_height=110,
                                        pic_bk_color=background, table_line_color=background)

    # 在整张图上提取文字，可检测越过单元格边界的墨迹。
    ink = __text_ink(image, background)
    left, top, right, bottom = ink.getbbox()
    (x0, y0, x1, y1), _ = rectangles[1]
    assert x0 <= left < right <= x1 and y0 <= top < bottom <= y1
    assert abs((top + bottom) / 2 - (y0 + y1) / 2) <= 1
    if align == 'center':
        assert abs((left + right) / 2 - (x0 + x1) / 2) <= 1
    elif align == 'left':
        assert abs(left - x0 - 5) <= 1
    else:
        assert abs(x1 - right - 5) <= 1

    reference = Image.new('RGB', image.size, background)
    ImageDraw.Draw(reference).multiline_text((10, 10), content, font=main.get_font(font_size=26),
                                             fill=foreground, spacing=4, align='left')
    reference_ink = __text_ink(reference, background)
    assert ink.crop(ink.getbbox()).tobytes() == reference_ink.crop(reference_ink.getbbox()).tobytes()


def test_multiline_data_size_adds_padding_once(monkeypatch):
    rectangles, _ = record_draw(monkeypatch)
    content = 'j中8A\njg'
    with no_warnings():
        main.generate_table_pic(1, 1, [], {'content': []}, {'content': [[content]], 'font_size': 26},
                                cell_width=1, cell_height=1)
    font = main.get_font(font_size=26)
    left, top, right, bottom = ImageDraw.Draw(Image.new('L', (1, 1))).multiline_textbbox(
        (0, 0), content, font=font, spacing=4, align='left',
    )
    (x0, y0, x1, y1), _ = rectangles[1]
    assert x1 - x0 == right - left + 20
    assert y1 - y0 == bottom - top + 20


@pytest.mark.parametrize('content', ['jWide header', 'row\nmerged'], ids=['single-line', 'multiline'])
def test_header_grows_to_fit_text_and_contains_ink(monkeypatch, content):
    rectangles, _ = record_draw(monkeypatch)
    background = '#dbeaf2'
    header = {'content': ['', content], 'font_size': {1: 36}, 'bk_color': background, 'fore_color': '#294273'}
    # 数据文字与背景同色，整张图中可见的墨迹只来自待测表头。
    with no_warnings():
        image = main.generate_table_pic(
            2, 2, [], header, {'content': [['x', 'x']], 'bk_color': background, 'fore_color': background},
            cell_width=1, cell_height=1, pic_bk_color=background, table_line_color=background,
        )
    font = main.get_font(font_size=36)
    if '\n' in content:
        l, t, r, b = ImageDraw.Draw(Image.new('L', (1, 1))).multiline_textbbox(
            (0, 0), content, font=font, spacing=4, align='left',
        )
        width, height = r - l, b - t
    else:
        width, height = font.getbbox(content)[2:]
    (x0, y0, x1, y1), _ = rectangles[2]
    assert (x1 - x0, y1 - y0) == (width + 20, height + 20)
    left, top, right, bottom = __text_ink(image, background).getbbox()
    assert x0 <= left < right <= x1 and y0 <= top < bottom <= y1


def test_header_size_overrides_warn_only_below_required_dimensions(monkeypatch):
    rectangles, _ = record_draw(monkeypatch)
    content = 'Header'
    right, bottom = main.get_font(font_size=30).getbbox(content)[2:]
    width, height = right + 20, bottom + 20

    def render(w, h):
        main.generate_table_pic(1, 1, [], {'content': [content]}, {'content': []},
                                col_width_dict={0: w}, row_height_dict={0: h})
        (x0, y0, x1, y1), _ = rectangles[-1]
        assert (x1 - x0, y1 - y0) == (w, h)

    with no_warnings():
        render(width, height)
    with pytest.warns(TablePicWarning) as caught:
        render(width - 1, height - 1)
    assert len(caught) == 1
    message = str(caught[0].message)
    assert '列宽' in message and '行高' in message
