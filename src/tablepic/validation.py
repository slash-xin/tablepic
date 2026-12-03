"""校验表格的可见内容、合并范围与样式配置。"""
import os
import warnings
from collections.abc import Mapping
from numbers import Integral, Real

import PIL


class TablePicWarning(UserWarning):
    """表格仍可绘制，部分配置被忽略或使用了默认值。"""


class WarningCollector:
    """收集一次渲染中的问题，按类别合并成一条告警。"""

    def __init__(self):
        self._groups = {}

    def add(self, category, detail):
        self._groups.setdefault(category, []).append(detail)

    def __bool__(self):
        return bool(self._groups)

    def message(self):
        return '；'.join(f'{category}：{"、".join(details)}'
                        for category, details in self._groups.items())


def cell_keys(i, j, row_num, col_num, visible_index):
    """按优先级返回新接口中同一可见格的全部键。"""
    return [visible_index, f'{i}-{j}', f'{i},{j}', f'{i},{j-col_num}',
            f'{i-row_num},{j}', f'{i-row_num},{j-col_num}']


def __integer(value):
    return isinstance(value, Integral) and not isinstance(value, bool)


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
        # 字典会将 True、1.0 等同于整数键 1，需在按序号查找前区分类型。
        if not isinstance(key, str) and not (allow_sequential_index and __integer(key)):
            raise ValueError(f'cell_merge_dict[{key!r}] 的键无法识别')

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
__COLOR = (str, tuple, Integral, type(None))
__TITLE_STYLES = {'font_size': __FONT_SIZE, 'color': __COLOR, 'align': str}
__NEW_TITLE = dict(__TITLE_STYLES, font_path=(str, os.PathLike), padding_t=Real,
                   padding_b=Real, padding_h=Real, x_offset=Real)
__OLD_TITLE = dict(__TITLE_STYLES, height=Real)
__NEW_CELL = {'font_path': str, 'font_size': int, 'back_color': str, 'fore_color': str,
              'align_h': str, 'align_v': str, 'icon_config': str,
              'newline_margin_rate': Real, 'padding_h': Real, 'padding_v': Real}
__OLD_CELL = {'font_size': int, 'bk_color': str, 'fore_color': str, 'align': str}
# 单格、整行和整列的样式值会直接交给字体或绘图函数，支持路径对象和颜色元组。
__NEW_OVERRIDES = {'font_path': (str, os.PathLike), 'font_size': __FONT_SIZE, 'back_color': __COLOR,
                   'fore_color': __COLOR, 'align_h': str, 'align_v': str, 'icon_config': str}
__OLD_OVERRIDES = dict(__OLD_CELL, font_size=__FONT_SIZE, bk_color=__COLOR, fore_color=__COLOR)


def __style_overrides(values, position, expected_type, inherit_none, collector):
    """删除类型不符的逐格配置，使该位置继续查找行、列和默认样式。"""
    result = {}
    for index, value in values.items():
        if isinstance(value, expected_type) or (value is None and inherit_none):
            result[index] = value
        else:
            collector.add('样式类型错误，使用默认值', f'{position}[{index!r}]')
    return result if len(result) != len(values) else values


def __config(config, name, styles, collector, overrides=None):
    """保留有效样式的优先级；无需回退时继续使用传入的配置。"""
    if not isinstance(config, dict) or 'content' not in config:
        raise ValueError(f'{name} 缺少 content 键')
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
            result[key] = __style_overrides(value, position, overrides[key], inherit_none, collector)
            if result[key] is not value:
                changed = True
        elif value is None and (styles is __NEW_TITLE or (styles is __NEW_CELL and per_cell)):
            continue
        else:
            # 旧接口按精确类型区分标量与字典；新接口接受标量类型的子类。
            valid = type(value) is styles[key] if styles is __OLD_CELL else isinstance(value, styles[key])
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
    cells = __config(cell_dict, 'cell_dict', __NEW_CELL, issues, __NEW_OVERRIDES)
    content = __sequence(cells['content'], "cell_dict['content']", allow_text=True)
    if len(content) and isinstance(content[0], list):
        if len(content) != row_num:
            raise ValueError(f"cell_dict['content'] 有 {len(content)} 行，应与 row_num={row_num} 一致")
        for i, row in enumerate(content):
            __sequence(row, f"cell_dict['content'][{i}]")
            if len(row) != col_num:
                raise ValueError(f"cell_dict['content'][{i}] 有 {len(row)} 列，应与 col_num={col_num} 一致")
        for i, j in order:
            __text(content[i][j], f"cell_dict['content'][{i}][{j}]（锚点 {(i, j)}）")
    else:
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
    header = __config(header_dict, 'header_dict', __OLD_CELL, issues, __OLD_OVERRIDES)
    data = __config(data_dict, 'data_dict', __OLD_CELL, issues, __OLD_OVERRIDES)
    rows = __sequence(data['content'], "data_dict['content']")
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
