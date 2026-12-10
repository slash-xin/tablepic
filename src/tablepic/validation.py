"""校验表格的可见内容、合并范围与样式配置。"""
import os
import re
import warnings
from collections.abc import Mapping
from decimal import Decimal
from math import inf
from numbers import Integral, Real

import PIL


class TablePicWarning(UserWarning):
    """表格仍可绘制，部分配置被忽略或使用了默认值。"""


class WarningCollector:
    """收集一次渲染中的问题，按类别合并成一条告警。"""

    def __init__(self):
        self._groups = {}

    def add(self, category, detail, limit=None):
        details, _ = self._groups.setdefault(category, ([], limit))
        details.append(detail)

    def __bool__(self):
        return bool(self._groups)

    def message(self):
        groups = []
        for category, (details, limit) in self._groups.items():
            if limit is not None:
                details = [*details[:limit], f'共 {len(details)} 个']
            groups.append(f'{category}：{"、".join(details)}')
        return '；'.join(groups)


def cell_keys(i, j, row_num, col_num, visible_index):
    """按优先级返回新接口中同一可见格的全部键。"""
    return [visible_index, f'{i}-{j}', f'{i},{j}', f'{i},{j-col_num}',
            f'{i-row_num},{j}', f'{i-row_num},{j-col_num}']


def __integer(value):
    return isinstance(value, Integral) and not isinstance(value, bool)


def _validate_size_dict(sizes, count, name, collector):
    """保留有效的行高或列宽，向本次渲染的收集器报告被忽略的项。"""
    if sizes is None:
        return {}
    if not isinstance(sizes, dict):
        raise ValueError(f'{name} 必须是字典')
    result = {}
    for index, size in sizes.items():
        if not __integer(index) or not 0 <= index < count:
            collector.add('尺寸配置无效', f'{name}[{index!r}] 的索引应为 0 到 {count - 1} 的整数')
            continue
        if isinstance(size, Decimal):
            positive = size.is_finite() and size > 0
        else:
            positive = isinstance(size, Real) and not isinstance(size, bool) and 0 < size < inf
        if positive and (pixels := int(size)) == size:
            result[index] = pixels
        else:
            collector.add('尺寸配置无效', f'{name}[{index!r}] 的值应为正整数，收到 {size!r}')
    return result


def __sequence(value, position, allow_text=False):
    # 表格原本按下标读取内容，也支持数组等未注册为 Sequence 的有序容器。
    if isinstance(value, Mapping) or (isinstance(value, (str, bytes)) and not allow_text):
        raise ValueError(f'{position} 必须是有序序列')
    if not hasattr(value, '__getitem__'):
        raise ValueError(f'{position} 必须是可按下标访问的序列')
    try:
        len(value)
    except TypeError:
        raise ValueError(f'{position} 必须是有长度的序列') from None
    return value


def resolve_merges(row_num, col_num, merge_dict, allow_sequential_index):
    """按行优先绑定合并键，返回全部可见锚点的跨度和被覆盖的坐标。"""
    for name, count in [('row_num', row_num), ('col_num', col_num)]:
        if not __integer(count) or count <= 0:
            raise ValueError(f'{name} 必须为正整数，收到 {count!r}')
    if merge_dict is None:
        merge_dict = {}
    if not isinstance(merge_dict, dict):
        raise ValueError('cell_merge_dict 必须是字典')
    pending = dict(merge_dict)
    for key in pending:
        if allow_sequential_index:
            # 字典会将 True、1.0 等同于整数键 1，需在按序号查找前区分类型。
            if not isinstance(key, str) and not __integer(key):
                raise ValueError(f'cell_merge_dict[{key!r}] 的键无法识别')
        elif not isinstance(key, str) or not re.fullmatch(r'[0-9]+-[0-9]+', key):
            raise ValueError(f"cell_merge_dict[{key!r}] 的键无法识别，应为 '行-列'")

    anchors = {}
    covered = set()
    for i in range(row_num):
        for j in range(col_num):
            coord = (i, j)
            if not pending:
                if coord not in covered:
                    anchors[coord] = (0, 0)
                continue
            keys = (cell_keys(i, j, row_num, col_num, len(anchors)) if allow_sequential_index
                    else [f'{i}-{j}'])
            if coord in covered:
                # 序号只属于可见格，坐标键却可能明确指向被覆盖的格。
                for key in (keys[1:] if allow_sequential_index else keys):
                    if key in pending:
                        raise ValueError(f'cell_merge_dict[{key!r}] 的锚点 {coord} 已被覆盖，合并区域重叠')
                continue
            for key in keys:
                if key in pending:
                    span = pending.pop(key)
                    break
            else:
                span = None

            if span is None:
                anchors[coord] = (0, 0)
                continue
            position = f'cell_merge_dict[{key!r}] 在 {coord} 的跨度'
            __sequence(span, position)
            if len(span) != 2 or not all(__integer(n) and n >= 0 for n in span):
                raise ValueError(f'{position} 必须是两个非负整数')
            down, right = map(int, span)
            if down >= row_num - i or right >= col_num - j:
                raise ValueError(f'cell_merge_dict[{key!r}] 从 {coord} 合并到 {(i+down, j+right)} 越界')
            anchors[coord] = (down, right)
            for r in range(i, i + down + 1):
                for c in range(j, j + right + 1):
                    if (r, c) == coord:
                        continue
                    if (r, c) in covered:
                        raise ValueError(f'cell_merge_dict[{key!r}] 的合并范围在 {(r, c)} 重叠')
                    covered.add((r, c))
    if pending:
        key = next(iter(pending))
        raise ValueError(f'cell_merge_dict[{key!r}] 未匹配可见锚点，请检查键格式、索引越界或重复指定')
    return anchors, covered


# Pillow 10 起允许直接向字体传入小数字号。标量单元格样式仍按原接口取整型。
__FONT_SIZE = Real if int(PIL.__version__.split('.')[0]) >= 10 else Integral
__COLOR = (str, tuple, Integral)
__TITLE_STYLES = {'font_size': __FONT_SIZE, 'color': __COLOR, 'align': str}
__NEW_TITLE = dict(__TITLE_STYLES, font_path=(str, os.PathLike), padding_t=Real,
                   padding_b=Real, padding_h=Real, x_offset=Real)
__OLD_TITLE = dict(__TITLE_STYLES, height=Real)
__NEW_CELL = {'font_path': (str, os.PathLike), 'font_size': int, 'back_color': str, 'fore_color': str,
              'align_h': str, 'align_v': str, 'icon_config': str,
              'newline_margin_rate': Real, 'padding_h': Real, 'padding_v': Real}
__OLD_CELL = {'font_size': int, 'bk_color': str, 'fore_color': str, 'align': str}
# 单格、整行和整列的样式值会直接交给字体或绘图函数，支持路径对象和颜色元组。
__NEW_OVERRIDES = {'font_path': (str, os.PathLike), 'font_size': __FONT_SIZE, 'back_color': __COLOR,
                   'fore_color': __COLOR, 'align_h': str, 'align_v': str, 'icon_config': str}
__OLD_OVERRIDES = dict(__OLD_CELL, font_size=__FONT_SIZE, bk_color=__COLOR, fore_color=__COLOR)


def __valid_style_value(value, expected_type):
    """判断样式值是否符合期望类型，同时排除布尔值（bool 是 int/Real 的子类）。"""
    return not isinstance(value, bool) and isinstance(value, expected_type)


def __style_key_token(key):
    """返回可匹配样式键的规范令牌；非字符串、非整数键（含 bool、float）返回 None。"""
    if isinstance(key, str):
        return ('str', key)
    if __integer(key):
        return ('int', int(key))
    return None


def __complex_style_keys(anchors, row_num, col_num):
    for i in range(-int(row_num), row_num):
        yield f'r{i}'
    for j in range(-int(col_num), col_num):
        yield f'c{j}'
    for index, (i, j) in enumerate(anchors):
        yield from cell_keys(i, j, row_num, col_num, index)


def __legacy_data_style_keys(data_cells, header_row):
    for row, coords in data_cells.items():
        for _, col in coords:
            yield f'r{row-header_row}'
            yield f'c{col}'
            yield f'{row-header_row}-{col}'


def __style_overrides(values, position, expected_type, inherit_none, unmatched, collector):
    """忽略未匹配的键和类型不符的样式，保留有效配置的优先级。"""
    result = {}
    for index, value in values.items():
        token = __style_key_token(index)
        if token is None or token in unmatched:
            collector.add('未匹配到单元格的样式键', f'{position}[{index!r}]', limit=5)
        elif __valid_style_value(value, expected_type) or (value is None and inherit_none):
            result[index] = value
        else:
            collector.add('样式类型错误，使用默认值', f'{position}[{index!r}]')
    return result if len(result) != len(values) else values


def __required_content(config, name):
    if not isinstance(config, dict) or 'content' not in config:
        raise ValueError(f'{name} 缺少 content 键')
    return config['content']


def __config(config, name, styles, collector, overrides=None, valid_keys=()):
    """保留有效样式的优先级；无需回退时继续使用传入的配置。"""
    __required_content(config, name)
    unmatched = {token for key in overrides or () if isinstance(config.get(key), dict)
                 for index in config[key] if (token := __style_key_token(index)) is not None}
    if unmatched:
        # 只存储用户指定的键，不为每个可见格额外保留全部别名。
        for key in valid_keys:
            unmatched.discard(__style_key_token(key))
            if not unmatched:
                break
    result = config.copy()
    changed = False
    for key, value in config.items():
        if key == 'content':
            continue
        if key not in styles:
            collector.add('未知配置键', f'{name}[{key!r}]')
            continue
        position = f'{name}[{key!r}]'
        per_cell = overrides is not None and key in overrides
        if per_cell and isinstance(value, dict):
            inherit_none = styles is __NEW_CELL or name == 'data_dict'
            result[key] = __style_overrides(value, position, overrides[key], inherit_none, unmatched, collector)
            if result[key] is not value:
                changed = True
        elif value is None and (styles is __NEW_TITLE or (styles is __NEW_CELL and per_cell)):
            continue
        else:
            # 旧接口按精确类型区分标量与字典；新接口接受标量类型的子类（排除 bool）。
            valid = type(value) is styles[key] if styles is __OLD_CELL else __valid_style_value(value, styles[key])
            if not valid:
                collector.add('样式类型错误，使用默认值', position)
                del result[key]
                changed = True
    return result if changed else config


def __text(value, position):
    if not isinstance(value, str):
        raise ValueError(f'{position} 的可见内容必须是字符串')


def __titles(items, name, styles, collector):
    result = []
    for index, item in enumerate(__sequence(items, name)):
        position = f'{name}[{index}]'
        config = __config(item, position, styles, collector)
        __text(config['content'], f"{position}['content']")
        result.append(config)
    return result


def __linear_content(config, name, coords, collector):
    """将一维文本按可见格序号绑定，裁去不参与绘图的尾部项。"""
    items = __sequence(config['content'], f"{name}['content']", allow_text=True)
    if len(items) < len(coords):
        raise ValueError(f"{name}['content'] 的第 {len(items)} 项缺失，对应可见锚点 {coords[len(items)]}")
    for index, coord in enumerate(coords):
        __text(items[index], f"{name}['content'][{index}]（锚点 {coord}）")
    if len(items) > len(coords):
        collector.add('多余的尾部内容', f"{name}['content'] 从索引 {len(coords)} 起忽略 {len(items)-len(coords)} 项")
        config = dict(config, content=[items[index] for index in range(len(coords))])
    return config


def validate_complex_table_pic(row_num, col_num, title_list, cell_dict, footnote_list, cell_merge_dict,
                               *, collector=None, normalized=None):
    """校验新接口；可通过 normalized 取回供绘图使用的配置。"""
    issues = collector if collector is not None else WarningCollector()
    anchors, covered = resolve_merges(row_num, col_num, cell_merge_dict, True)
    order = list(anchors)
    titles = __titles(title_list, 'title_list', __NEW_TITLE, issues)
    footnotes = __titles(footnote_list, 'footnote_list', __NEW_TITLE, issues)
    cells = __config(cell_dict, 'cell_dict', __NEW_CELL, issues, __NEW_OVERRIDES,
                     __complex_style_keys(order, row_num, col_num))
    content = __sequence(cells['content'], "cell_dict['content']", allow_text=True)
    first = content[0] if len(content) else None
    if isinstance(first, list):
        if len(content) != row_num:
            raise ValueError(f"cell_dict['content'] 有 {len(content)} 行，应与 row_num={row_num} 一致")
        for i, row in enumerate(content):
            __sequence(row, f"cell_dict['content'][{i}]")
            if len(row) != col_num:
                raise ValueError(f"cell_dict['content'][{i}] 有 {len(row)} 列，应与 col_num={col_num} 一致")
        for i, j in order:
            __text(content[i][j], f"cell_dict['content'][{i}][{j}]（锚点 {(i, j)}）")
    else:
        if not isinstance(first, str):
            try:
                iter(first)
            except TypeError:
                pass
            else:
                raise ValueError("cell_dict['content'][0]：二维内容请使用列表的列表")
        cells = __linear_content(cells, 'cell_dict', order, issues)
    if normalized is not None:
        normalized.update(title_list=titles, footnote_list=footnotes, cell_dict=cells)
    if collector is None and issues:
        warnings.warn(issues.message(), TablePicWarning, stacklevel=2)
    return {'anchors': anchors, 'covered': covered, 'visible_order': order}


def validate_generate_table_pic(row_num, col_num, title_list, header_dict, data_dict, footnote_list,
                                cell_merge_dict, *, collector=None, normalized=None):
    """校验旧接口，按物理行返回表头与数据区各自的可见格。"""
    issues = collector if collector is not None else WarningCollector()
    anchors, covered = resolve_merges(row_num, col_num, cell_merge_dict, False)
    titles = __titles(title_list, 'title_list', __OLD_TITLE, issues)
    footnotes = __titles(footnote_list, 'footnote_list', __OLD_TITLE, issues)
    rows = __sequence(__required_content(data_dict, 'data_dict'), "data_dict['content']")
    header_row = row_num - len(rows)
    if header_row < 0:
        raise ValueError(f"data_dict['content'] 有 {len(rows)} 行，超过 row_num={row_num}")
    header_cells = []
    data_cells = {i: [] for i in range(header_row, row_num)}
    for coord in anchors:
        if coord[0] < header_row:
            header_cells.append(coord)
        else:
            data_cells[coord[0]].append(coord)
    header = __config(header_dict, 'header_dict', __OLD_CELL, issues, __OLD_OVERRIDES,
                      range(len(header_cells)))
    data = __config(data_dict, 'data_dict', __OLD_CELL, issues, __OLD_OVERRIDES,
                    __legacy_data_style_keys(data_cells, header_row))
    header = __linear_content(header, 'header_dict', header_cells, issues)
    for i, coords in data_cells.items():
        position = f"data_dict['content'][{i-header_row}]（物理行 {i}）"
        row = __sequence(rows[i-header_row], position)
        if len(row) not in (len(coords), col_num):
            raise ValueError(f'{position} 有 {len(row)} 项，应为可见格数 {len(coords)} 或整行列数 {col_num}')
        for index, coord in enumerate(coords):
            j = coord[1] if len(row) == col_num else index
            __text(row[j], f'{position}[{j}]（锚点 {coord}）')
    if normalized is not None:
        normalized.update(title_list=titles, footnote_list=footnotes, header_dict=header, data_dict=data)
    if collector is None and issues:
        warnings.warn(issues.message(), TablePicWarning, stacklevel=2)
    return {'anchors': anchors, 'covered': covered, 'header_row': header_row,
            'header_cells': header_cells, 'data_cells': data_cells}
