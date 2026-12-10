'''新旧 API 校验、合并定位及告警的回归测试。'''
import inspect
from pathlib import Path
import re
import warnings
from decimal import Decimal

import numpy as np
import pytest
from PIL import Image, ImageDraw

from tablepic import FontNotFoundError, main
from tablepic.font import bundled_font_path
from tablepic.validation import (
    TablePicWarning, resolve_merges, validate_complex_table_pic, validate_generate_table_pic,
)
from test_legacy_api import no_warnings


def __complex(**changes):
    params = dict(row_num=2, col_num=2, title_list=[], cell_dict={'content': ['A', 'B', 'C', 'D']})
    return main.complex_table_pic(**{**params, **changes})


def __legacy(**changes):
    params = dict(row_num=2, col_num=2, title_list=[], header_dict={'content': ['A', 'B']},
                  data_dict={'content': [['C', 'D']]})
    return main.generate_table_pic(**{**params, **changes})


def __same_pixels(actual, expected):
    assert actual.mode == expected.mode
    assert actual.size == expected.size
    assert actual.tobytes() == expected.tobytes()


@pytest.mark.parametrize('render', [__complex, __legacy])
@pytest.mark.parametrize(('key', 'value'), [
    ('row_num', 0), ('row_num', True), ('col_num', -1), ('col_num', 2.0),
])
def test_invalid_dimension_names_argument(render, key, value):
    with pytest.raises(ValueError, match=key):
        render(**{key: value})


@pytest.mark.parametrize(('render', 'overrides', 'where'), [
    (__complex, {'cell_dict': {}}, 'content'),
    (__legacy, {'header_dict': {}}, 'content'),
    (__legacy, {'data_dict': {}}, 'content'),
    (__complex, {'title_list': [{}]}, 'content'),
    (__legacy, {'footnote_list': [{}]}, 'content'),
    (__complex, {'cell_dict': {'content': ['A', 'B', 'C', None]}}, '1|3'),
    (__complex, {'cell_dict': {'content': [['A', 'B'], ['C', 8]]}}, '1'),
    (__legacy, {'header_dict': {'content': ['A', None]}}, '1'),
    (__legacy, {'data_dict': {'content': [['C', None]]}}, '1'),
    (__complex, {'cell_dict': {'content': ['A', 'B', 'C']}}, '1|3'),
    (__complex, {'cell_dict': {'content': []}}, '0|content'),
    (__legacy, {'header_dict': {'content': ['A']}}, '1'),
    (__complex, {'cell_dict': {'content': [['A', 'B']]}}, 'content|row_num|行'),
    (__complex, {'cell_dict': {'content': [['A', 'B'], ['C']]}}, '1'),
    (__complex, {'cell_dict': {'content': [['A', 'B'], ['C', 'D', 'E']]}}, '1'),
    (__legacy, {'data_dict': {'content': [['C']]}}, '1'),
    (__legacy, {'data_dict': {'content': [['C', 'D', 'E']]}}, '1'),
    (__legacy, {'data_dict': {'content': [['A', 'B']] * 3}}, 'row_num|data_dict|行'),
])
def test_bad_content_has_location(render, overrides, where):
    with pytest.raises(ValueError, match=where):
        render(**overrides)


@pytest.mark.parametrize('content', [
    [('A', 'B'), ('C', 'D')], np.array([['A', 'B'], ['C', 'D']]),
])
def test_non_list_first_row_reports_required_grid_format(content):
    with pytest.raises(ValueError) as caught:
        __complex(cell_dict={'content': content})
    assert "cell_dict['content'][0]" in str(caught.value)
    assert '二维内容请使用列表的列表' in str(caught.value)


def test_flat_tuple_content_keeps_pixels():
    with no_warnings():
        __same_pixels(__complex(cell_dict={'content': ('A', 'B', 'C', 'D')}), __complex())


@pytest.mark.parametrize(('merges', 'where'), [
    ({'0-0': [1]}, '0-0'), ({'0-0': [0, 0, 0]}, '0-0'), ({'0-0': [-1, 0]}, '0-0'),
    ({'0-0': [0, 1.5]}, '0-0'), ({'0-0': [False, 0]}, '0-0'),
    ({'0-1': [0, 2]}, '0-1'), ({'2-0': [0, 0]}, '2-0'), ({'0_0': [0, 0]}, '0_0'),
    ({'0-0': [0, 1], 5: [0, 0]}, '5'),
    # 后一个锚点本身已被覆盖，反转字典插入顺序仍按行优先判断。
    ({'1-1': [0, 1], '0-0': [1, 1]}, '1-1'),
    # 两个锚点都可见，但它们的区域在 (1, 1) 相交。
    ({'0-1': [1, 0], '1-0': [0, 1]}, '1-0|1[,， -]+1'),
    # 同一个锚点只消费优先级最高的键，其余别名仍要报告。
    ({'0,0': None, '0-0': None, 0: [0, 1]}, '0-0|0,0'),
])
def test_invalid_merge_has_location(merges, where):
    with pytest.raises(ValueError, match=where):
        resolve_merges(2, 3, merges, allow_sequential_index=True)


@pytest.mark.parametrize('key', [0, '0,0', '0,-1', '-1,0', '-1-0', '0--1', '0_0'])
def test_legacy_coordinates_reject_invalid_key(key):
    # 即使另一个键的跨度越界，也会先在入口报告键格式。
    with pytest.raises(ValueError, match="键无法识别，应为 '行-列'") as caught:
        main.generate_table_rec_coord(2, 3, [4, 8], cell_merge_dict={'0-0': [2, 3], key: [0, 0]})
    assert f'cell_merge_dict[{key!r}]' in str(caught.value)


def test_legacy_out_of_bounds_merge_key_has_valid_format():
    with pytest.raises(ValueError, match="'2-0'.*未匹配可见锚点"):
        main.generate_table_rec_coord(2, 3, [4, 8], cell_merge_dict={'2-0': [0, 0]})


@pytest.mark.parametrize('key', [1, '0-2', '0,2', '0,-2', '-2,2', '-2,-2'])
def test_merge_key_spellings_use_visible_index(key):
    # 第一行第二格被覆盖，序号 1 指向坐标 (0, 2)。
    anchors, covered = resolve_merges(2, 4, {'0-0': [0, 1], key: [1, 0]}, True)
    assert covered == {(0, 1), (1, 2)}
    assert anchors == {
        (0, 0): (0, 1), (0, 2): (1, 0), (0, 3): (0, 0),
        (1, 0): (0, 0), (1, 1): (0, 0), (1, 3): (0, 0),
    }


def test_noop_merges_keep_normal_coordinates():
    expected = main.generate_table_rec_coord(2, 2, [4, 8])
    with no_warnings():
        actual = main.generate_table_rec_coord(2, 2, [4, 8], cell_merge_dict={'0-0': None, '1-1': [0, 0]})
    assert actual == expected
    assert len(actual) == 2


def test_complex_validation_orders_only_visible_content():
    cells = {'content': [['A', object(), 'B'], [None, '서울', 'C']]}
    merges = {0: [1, 1], 1: None}
    with no_warnings():
        layout = validate_complex_table_pic(2, 3, [], cells, [], merges)
        image = __complex(col_num=3, cell_dict=cells, cell_merge_dict=merges)
        reference = __complex(col_num=3, cell_dict={'content': ['A', 'B', 'C']}, cell_merge_dict=merges)
    assert layout == {
        'anchors': {(0, 0): (1, 1), (0, 2): (0, 0), (1, 2): (0, 0)},
        'covered': {(0, 1), (1, 0), (1, 1)}, 'visible_order': [(0, 0), (0, 2), (1, 2)],
    }
    __same_pixels(image, reference)


def test_legacy_validation_partitions_header_and_data_rows():
    merges = {'0-0': [1, 0], '0-1': [0, 1]}
    with no_warnings():
        layout = validate_generate_table_pic(
            4, 3, [], {'content': ['A', 'B', 'C', 'D']},
            {'content': [['E', 'F', 'G'], ['H', 'I', 'J']]}, [], merges,
        )
    assert set(layout) == {'anchors', 'covered', 'header_row', 'header_cells', 'data_cells'}
    assert layout['header_row'] == 2
    assert layout['header_cells'] == [(0, 0), (0, 1), (1, 1), (1, 2)]
    assert layout['data_cells'] == {2: [(2, 0), (2, 1), (2, 2)], 3: [(3, 0), (3, 1), (3, 2)]}
    assert layout['covered'] == {(1, 0), (0, 2)}
    assert layout['anchors'][(0, 0)] == (1, 0)


@pytest.mark.parametrize('row', [['C', 'F'], ['C', None, None, 'F']])
def test_legacy_validator_accepts_two_lengths_for_merged_data_row(row):
    with no_warnings():
        layout = validate_generate_table_pic(
            2, 4, [], {'content': ['A'] * 4}, {'content': [row]}, [], {'1-0': [0, 2]},
        )
    assert layout['data_cells'] == {1: [(1, 0), (1, 3)]}


def test_legacy_validator_rejects_ambiguous_data_row_length():
    with pytest.raises(ValueError) as caught:
        validate_generate_table_pic(
            2, 4, [], {'content': ['A'] * 4}, {'content': [['C', 'D', 'F']]}, [], {'1-0': [0, 2]},
        )
    # 信息中标识物理行号 1 并给出紧凑行、整宽行分别所需的长度。
    assert all(str(n) in str(caught.value) for n in (1, 2, 4))


@pytest.mark.parametrize('render', [__complex, __legacy])
def test_font_path_precedes_validation_and_validation_precedes_coverage(tmp_path, render):
    with pytest.raises(FontNotFoundError):
        render(row_num=0, font_path=tmp_path / 'missing.ttf')
    with pytest.raises(ValueError, match='row_num'):
        render(row_num=0, title_list=[{'content': '서울'}])


@pytest.mark.parametrize(('render', 'unknowns', 'field'), [
    (__complex, {'cell_dict': {'content': ['A', 'B', 'C', 'D'], 'colour': '#fff'}}, 'colour'),
    (__complex, {'title_list': [{'content': 'A', 'height': 10}]}, 'height'),
    (__complex, {'footnote_list': [{'content': 'B', 'width': 10}]}, 'width'),
    (__legacy, {'header_dict': {'content': ['A', 'B'], 'back_color': '#fff'}}, 'back_color'),
    (__legacy, {'data_dict': {'content': [['C', 'D']], 'align_h': 'left'}}, 'align_h'),
    (__legacy, {'title_list': [{'content': 'A', 'padding_b': 0}]}, 'padding_b'),
    (__legacy, {'footnote_list': [{'content': 'B', 'x_offset': 0}]}, 'x_offset'),
])
def test_unknown_config_key_warns_once(render, unknowns, field):
    assert issubclass(TablePicWarning, UserWarning)
    with pytest.warns(TablePicWarning, match=field) as caught:
        render(**unknowns)
    assert len(caught) == 1


@pytest.mark.parametrize(('render', 'field', 'wrong'), [
    (__complex, 'cell_dict', {'content': ['A', 'B', 'C', 'D'], 'font_size': '20'}),
    (__complex, 'cell_dict', {'content': ['A', 'B', 'C', 'D'], 'font_size': {'0-1': '20'}}),
    (__complex, 'footnote_list', [{'content': 'Note', 'font_size': '20'}]),
    (__legacy, 'header_dict', {'content': ['A', 'B'], 'font_size': '20'}),
    (__legacy, 'data_dict', {'content': [['C', 'D']], 'font_size': {'c1': '20'}}),
    (__legacy, 'title_list', [{'content': 'Title', 'font_size': '40'}]),
])
def test_wrong_style_warns_once_and_uses_default(render, field, wrong):
    if isinstance(wrong, list):
        content = [{'content': item['content']} for item in wrong]
    else:
        content = {'content': wrong['content']}
    with no_warnings():
        reference = render(**{field: content})
    with pytest.warns(TablePicWarning, match='font_size') as caught:
        actual = render(**{field: wrong})
    assert len(caught) == 1
    __same_pixels(actual, reference)


def test_bad_specific_style_preserves_next_valid_override():
    cells = {'content': ['A', 'B', 'C', 'D']}
    styles = {'0-0': 32, 'c1': 28, 'r0': 12}
    with no_warnings():
        reference = __complex(cell_dict=dict(cells, font_size=styles))
    with pytest.warns(TablePicWarning, match='font_size') as caught:
        actual = __complex(cell_dict=dict(cells, font_size={**styles, 0: 'bad', '0-1': 'bad'}))
    assert len(caught) == 1
    __same_pixels(actual, reference)


@pytest.mark.parametrize(('name', 'value'), [
    ('font_path', 'ignored.ttf'), ('font_size', 30), ('back_color', '#f00'),
    ('fore_color', '#00f'), ('align_h', 'left'), ('align_v', 'top'),
    ('icon_config', 'arrow_up@#f00'),
])
def test_complex_unmatched_style_keys_warn_and_are_ignored(name, value):
    cells = {'content': ['A', 'B', 'C']}
    merges = {'0-0': [0, 1]}
    with no_warnings():
        reference = __complex(cell_dict=cells, cell_merge_dict=merges)
    # 合并覆盖的坐标、越界序号以及越界行列都匹配不到。
    keys = ['0-1', '0,-1', 3, 'r-3', 'c2']
    with pytest.warns(TablePicWarning, match='未匹配到单元格的样式键') as caught:
        actual = __complex(cell_dict={**cells, name: dict.fromkeys(keys, value)}, cell_merge_dict=merges)
    assert len(caught) == 1
    message = str(caught[0].message)
    assert all(f"cell_dict['{name}'][{key!r}]" in message for key in keys)
    assert '共 5 个' in message
    __same_pixels(actual, reference)


def test_complex_style_keys_accept_all_aliases_and_physical_axes():
    # 第二列和第二行均没有锚点，仍然允许用行列简写配置样式。
    merges = {0: [1, 1], 1: [1, 0]}
    valid = [0, 1, '0-2', '0,2', '0,-1', '-2,2', '-2,-1',
             'r0', 'r1', 'r-2', 'r-1', 'c0', 'c1', 'c2', 'c-3', 'c-2', 'c-1']
    with no_warnings():
        __complex(col_num=3, cell_dict={'content': ['A', 'B'], 'back_color': dict.fromkeys(valid, '#f00')},
                  cell_merge_dict=merges)


def test_unsigned_dimensions_keep_row_and_column_style_keys():
    cells = {'content': ['A'], 'back_color': {'r0': 'red', 'c0': 'blue'}}
    with no_warnings():
        validate_complex_table_pic(np.uint8(1), np.uint8(1), [], cells, [], {})


def test_legacy_style_keys_use_visible_headers_and_relative_data_coordinates():
    merges = {'0-0': [0, 1], '1-0': [0, 1]}
    header = {'content': ['A', 'B'], 'font_size': {0: 20, 1: 25}}
    data = {'content': [['C', 'D']], 'bk_color': dict.fromkeys(['r0', 'c0', 'c2', '0-2'], '#abc')}
    with no_warnings():
        reference = __legacy(col_num=3, header_dict=header, data_dict=data, cell_merge_dict=merges)
    bad_header = dict(header, align={2: 'left', '0': 'left'})
    bad_data = dict(data, fore_color=dict.fromkeys(['0-1', 'r1', 'c3', '1-2'], '#f00'))
    with pytest.warns(TablePicWarning, match='未匹配到单元格的样式键') as caught:
        actual = __legacy(col_num=3, header_dict=bad_header, data_dict=bad_data, cell_merge_dict=merges)
    assert len(caught) == 1
    message = str(caught[0].message)
    assert "header_dict['align'][2]" in message and "header_dict['align']['0']" in message
    assert all(f"data_dict['fore_color'][{key!r}]" in message for key in ['0-1', 'r1', 'c3'])
    assert '1-2' not in message and '共 6 个' in message
    __same_pixels(actual, reference)


def test_warning_combines_settings_extra_content_and_small_sizes(capsys):
    with no_warnings():
        expected = __complex()
    cells = {'content': ['A', 'B', 'C', 'D', '서울' * 100], 'font_size': '20', 'colour': 'black'}
    with pytest.warns(TablePicWarning) as caught:
        actual = __complex(cell_dict=cells, row_height_dict={0: 1}, col_width_dict={0: 1})
    assert len(caught) == 1
    assert caught[0].filename == __file__
    message = str(caught[0].message)
    assert 'colour' in message and 'font_size' in message
    assert re.search('content|尾部|多余', message)
    assert re.search('行高|row_height', message) and re.search('列宽|col_width', message)
    assert capsys.readouterr().out == ''
    __same_pixels(actual, expected)


def test_warning_points_to_public_api_call():
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always', TablePicWarning)
        call_line = inspect.currentframe().f_lineno + 1
        main.complex_table_pic(1, 1, [], {'content': ['A']}, col_width_dict={0: 1})
    warning, = caught
    assert warning.category is TablePicWarning
    assert (warning.filename, warning.lineno) == (__file__, call_line)


@pytest.mark.parametrize(('render', 'styles'), [
    (__complex, {'cell_dict': {'content': ['A', 'B', 'C', 'D'], 'colour': 'red',
                              'back_color': {'r2': 'blue'}}}),
    (__legacy, {'data_dict': {'content': [['C', 'D']], 'colour': 'red',
                             'bk_color': {'r2': 'blue'}}}),
])
def test_unknown_unmatched_and_invalid_size_emit_one_warning(render, styles):
    with no_warnings():
        expected = render()
    with pytest.warns(TablePicWarning) as caught:
        actual = render(**styles, col_width_dict={2: 100}, row_height_dict={0: -1})
    assert len(caught) == 1
    message = str(caught[0].message)
    for detail in ('未知配置键', 'colour', '未匹配到单元格的样式键', 'r2',
                   'col_width_dict[2]', 'row_height_dict[0]'):
        assert detail in message
    __same_pixels(actual, expected)


def test_legacy_extra_header_warns_and_draws_only_visible_content():
    with no_warnings():
        reference = __legacy()
    with pytest.warns(TablePicWarning) as caught:
        actual = __legacy(header_dict={'content': ['A', 'B', '서울' * 100]})
    assert len(caught) == 1
    assert caught[0].filename == __file__
    __same_pixels(actual, reference)


@pytest.mark.parametrize(('render', 'settings'), [
    (__complex, {'row_num': 3, 'cell_dict': {'content': ['A'] * 6}}),
    (__legacy, {'row_num': 3, 'data_dict': {'content': [['C', 'D'], ['E', 'F']]}}),
])
def test_invalid_size_indices_warn_once_and_leave_canvas_unchanged(render, settings):
    # 两列三行：索引 2 只适用于行高。其余非法索引均不得替代合法行列或扩大画布。
    widths = {0: 210, 2: 600, -1: 600, True: 600, '1': 600}
    heights = {2: 80, 3: 600, -1: 600, 0.0: 600, '1': 600}
    with no_warnings():
        reference = render(**settings, col_width_dict={0: 210}, row_height_dict={2: 80})
    with pytest.warns(TablePicWarning) as caught:
        actual = render(**settings, col_width_dict=widths, row_height_dict=heights)
    assert len(caught) == 1
    message = str(caught[0].message)
    for key in (2, -1, True, '1'):
        assert f'col_width_dict[{key!r}]' in message
    for key in (3, -1, 0.0, '1'):
        assert f'row_height_dict[{key!r}]' in message
    __same_pixels(actual, reference)


@pytest.mark.parametrize('render', [__complex, __legacy])
@pytest.mark.parametrize('size', [0, -1.5, True, None, '100', float('nan'), float('inf'),
                                  250.5, Decimal('250.5')])
def test_invalid_size_values_warn_once_and_use_automatic_size(render, size):
    with no_warnings():
        reference = render()
    with pytest.warns(TablePicWarning) as caught:
        actual = render(col_width_dict={0: size}, row_height_dict={1: size})
    assert len(caught) == 1
    message = str(caught[0].message)
    assert '尺寸配置无效' in message
    assert 'col_width_dict[0]' in message and 'row_height_dict[1]' in message
    __same_pixels(actual, reference)


@pytest.mark.parametrize(('size_type', 'extra'), [(int, 0), (float, 10), (Decimal, 10)])
def test_complex_integral_size_at_least_content_size_is_used(size_type, extra):
    settings = dict(row_num=1, col_num=1, cell_dict={'content': ['ABC']}, table_padding=0, table_line_width=0)
    with no_warnings():
        measured = __complex(**settings)
        width, height = measured.width + extra, measured.height + extra
        actual = __complex(**settings, col_width_dict={0: size_type(width)},
                           row_height_dict={0: size_type(height)})
    assert actual.size == (width, height)
    if extra == 0:
        __same_pixels(actual, measured)


def test_legacy_size_compares_content_and_keeps_user_overrides():
    text = 'ABC'
    width, height = main.get_font(font_size=20).getbbox(text)[2:]
    width, height = width + 20, height + 20
    # 默认格比内容大，等于文本所需尺寸的覆盖值仍无告警。
    settings = dict(col_num=1, header_dict={'content': ['A']}, data_dict={'content': [[text]]})
    with no_warnings():
        equal = __legacy(**settings, col_width_dict={0: width}, row_height_dict={1: height})
    with pytest.warns(TablePicWarning) as caught:
        smaller = __legacy(**settings, col_width_dict={0: width - 1}, row_height_dict={1: height - 2})
    assert len(caught) == 1
    assert re.search('行高|row_height', str(caught[0].message))
    assert re.search('列宽|col_width', str(caught[0].message))
    assert smaller.size == (equal.width - 1, equal.height - 2)


def test_valid_pillow_color_styles_keep_pixels():
    def render(color):
        return __complex(title_list=[{'content': 'Title', 'color': color}],
                         cell_dict={'content': ['A', 'B', 'C', 'D'], 'back_color': {'1-0': color}})
    with no_warnings():
        __same_pixels(render((15, 83, 120)), render('#0f5378'))


def test_numpy_content_keeps_existing_cell_order():
    with no_warnings():
        actual = __complex(cell_dict={'content': np.array(['A', 'B', 'C', 'D'])})
        __same_pixels(actual, __complex())
        actual = __legacy(header_dict={'content': np.array(['A', 'B'])},
                          data_dict={'content': np.array([['C', 'D']])})
        __same_pixels(actual, __legacy())


def test_fractional_title_padding_keeps_table_width():
    def render(padding):
        return __complex(title_list=[{'content': 'Title', 'padding_h': padding}])
    # 表格比这两种标题宽，原标题布局和画布尺寸相同。
    with no_warnings():
        __same_pixels(render(8.5), render(8))


def test_numeric_font_size_supported_by_pillow_keeps_pixels():
    try:
        font = main.get_font(font_size=16.5)
    except TypeError:
        pytest.skip('此版本的 Pillow 仅支持整数字号')

    text = 'ABC'
    _, top, width, bottom = font.getbbox(text)
    height = bottom - top
    reference = Image.new('RGBA', (width, 2 * height), 'white')
    draw = ImageDraw.Draw(reference)
    for y in (0, height):
        draw.text((0, y - top), text, font=font, fill='black')
    title = dict(content=text, padding_h=0, padding_t=0, padding_b=0, font_size=16.5)
    cell = dict(content=[text], padding_h=0, padding_v=0, font_size={'0-0': 16.5})
    with no_warnings():
        actual = main.complex_table_pic(1, 1, [title], cell, table_line_width=0,
                                        table_padding=0, pic_bk_color='white')
    __same_pixels(actual, reference)


def test_every_documented_style_key_is_accepted_without_warning():
    label = {
        'content': 'Title', 'font_size': 16, 'align': 'left', 'color': '#abcdef',
    }
    complex_label = dict(label, padding_h=5, padding_t=3, padding_b=1, x_offset=0, font_path=None)
    legacy_label = dict(label, height=40)
    cells = {
        'content': ['A', 'B', 'C', 'D'], 'font_path': {'r0': bundled_font_path()},
        'font_size': 12, 'back_color': '#ababab', 'fore_color': {'c-1': 'white'},
        'align_h': 'left', 'align_v': 'bottom', 'icon_config': {0: 'arrow_up@#f00'},
        'newline_margin_rate': 0.25, 'padding_h': 8, 'padding_v': 10,
    }
    legacy_style = dict(font_size=12, bk_color='white', fore_color='black', align='center')
    with no_warnings():
        __complex(title_list=[complex_label], footnote_list=[complex_label], cell_dict=cells)
        __legacy(title_list=[dict(legacy_label)], footnote_list=[dict(legacy_label)],
                 header_dict=dict(legacy_style, content=['A', 'B']),
                 data_dict=dict(legacy_style, content=[['C', 'D']]))


def test_validate_twenty_thousand_cells_with_many_merge_rules():
    rows, cols = 100, 200
    merges = {f'{i}-{j}': [0, 1] for i in range(rows) for j in range(0, cols, 2)}
    with no_warnings():
        layout = validate_complex_table_pic(rows, cols, [], {'content': ['A'] * len(merges)}, [], merges)
    assert len(layout['anchors']) == len(layout['covered']) == 10000
    assert layout['visible_order'][0] == (0, 0)
    assert layout['visible_order'][-1] == (99, 198)


@pytest.mark.parametrize(('render', 'field', 'wrong', 'key'), [
    (__complex, 'cell_dict', {'content': ['A', 'B', 'C', 'D'], 'font_size': True}, 'font_size'),
    (__complex, 'cell_dict', {'content': ['A', 'B', 'C', 'D'], 'font_size': {'0-0': False}}, 'font_size'),
    (__complex, 'cell_dict', {'content': ['A', 'B', 'C', 'D'], 'padding_h': True}, 'padding_h'),
    (__complex, 'cell_dict', {'content': ['A', 'B', 'C', 'D'], 'back_color': {'0-0': True}}, 'back_color'),
    (__complex, 'title_list', [{'content': 'Title', 'font_size': True}], 'font_size'),
    (__legacy, 'title_list', [{'content': 'Title', 'font_size': True}], 'font_size'),
    (__legacy, 'header_dict', {'content': ['A', 'B'], 'font_size': {0: True}}, 'font_size'),
    (__legacy, 'data_dict', {'content': [['C', 'D']], 'font_size': {'0-0': False}}, 'font_size'),
])
def test_bool_style_values_warn_and_use_default(render, field, wrong, key):
    content = [{'content': item['content']} for item in wrong] if isinstance(wrong, list) else {'content': wrong['content']}
    with no_warnings():
        reference = render(**{field: content})
    with pytest.warns(TablePicWarning, match=key) as caught:
        actual = render(**{field: wrong})
    assert len(caught) == 1
    __same_pixels(actual, reference)


@pytest.mark.parametrize(('render', 'field', 'style_key', 'bad_keys'), [
    (__complex, 'cell_dict', 'back_color', [True, False, 1.0, float('nan')]),
    (__legacy, 'header_dict', 'bk_color', [True, 0.0]),
])
def test_bool_and_float_style_keys_do_not_match_integer_indices(render, field, style_key, bad_keys):
    with no_warnings():
        reference = render()
    base = {'content': ['A', 'B', 'C', 'D']} if render is __complex else {'content': ['A', 'B']}
    with pytest.warns(TablePicWarning, match='未匹配到单元格的样式键') as caught:
        actual = render(**{field: {**base, style_key: dict.fromkeys(bad_keys, '#f00')}})
    assert len(caught) == 1
    __same_pixels(actual, reference)


def test_complex_scalar_font_path_accepts_pathlike():
    font_str = bundled_font_path()
    with no_warnings():
        reference = __complex(cell_dict={'content': ['A', 'B', 'C', 'D'], 'font_path': font_str})
        actual = __complex(cell_dict={'content': ['A', 'B', 'C', 'D'], 'font_path': Path(font_str)})
    __same_pixels(actual, reference)


def test_legacy_none_color_warns_and_falls_back_to_default():
    with no_warnings():
        title_ref = __legacy(title_list=[{'content': 'Title'}])
        header_ref = __legacy()
    with pytest.warns(TablePicWarning, match='color') as caught:
        title_actual = __legacy(title_list=[{'content': 'Title', 'color': None}])
    assert len(caught) == 1
    __same_pixels(title_actual, title_ref)

    with pytest.warns(TablePicWarning, match='bk_color') as caught:
        header_actual = __legacy(header_dict={'content': ['A', 'B'], 'bk_color': {0: None}})
    assert len(caught) == 1
    __same_pixels(header_actual, header_ref)


@pytest.mark.parametrize('render', [__complex, __legacy])
def test_size_dict_accepts_none_and_rejects_non_dict(render):
    with no_warnings():
        reference = render()
        actual = render(col_width_dict=None, row_height_dict=None)
    __same_pixels(actual, reference)

    with pytest.raises(ValueError, match='col_width_dict'):
        render(col_width_dict=[100])
    with pytest.raises(ValueError, match='row_height_dict'):
        render(row_height_dict=[50])
