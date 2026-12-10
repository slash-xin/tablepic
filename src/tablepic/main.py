'''
Author: xinyan
Date: 2023-06-13 17:12:25
LastEditors: xinyan
LastEditTime: 2024-03-20 11:38:53
Description: Generate a picture which contans a table.
History:
   2024.03.05: 新增主要函数 complex_table_pic 实现更加复杂的表格绘制，以及个性化控制。
'''
import os
import math
import functools
import warnings
from itertools import chain

import numpy as np
from PIL import Image, ImageFont, ImageDraw

from .font import FontError, FontNotFoundError, MissingGlyphError  # noqa: F401  异常类在此重新导出
from .font import check_font_coverage, codepoints, layout_engine_scope, load_font, load_font_cached, resolve_font_path
from .validation import (TablePicWarning, WarningCollector, _validate_size_dict, cell_keys, resolve_merges,
                         validate_complex_table_pic, validate_generate_table_pic)


def get_content_pos(rec_pos:list, content:str, font:ImageFont.FreeTypeFont, align:str='center'):
    content_list = content.split('\n')
    c_w, c_h = 0, 0
    for item in content_list:
        w, h = font.getbbox(item)[2:]
        c_w = max(c_w, w)
    c_h = h * len(content_list)
    return __legacy_block_pos(rec_pos, c_w, c_h, align)


def __legacy_block_pos(rec_pos, c_w, c_h, align):
    rec_width = rec_pos[2] - rec_pos[0]
    rec_height = rec_pos[3] - rec_pos[1]
    if align == 'center':
        return (int(rec_pos[0]+rec_width/2-c_w/2), int(rec_pos[1]+rec_height/2-c_h/2))
    elif align == 'right':
        return (int(rec_pos[0]+rec_width-c_w-5), int(rec_pos[1]+rec_height/2-c_h/2))
    elif align == 'left':
        return (int(rec_pos[0]+5), int(rec_pos[1]+rec_height/2-c_h/2))


_LEGACY_MEASURE_DRAW = ImageDraw.Draw(Image.new('RGB', (1, 1)))


def __legacy_text_block(font, content):
    """返回旧接口多行文字块的宽、高及边界框相对绘制原点的偏移。"""
    if '\n' not in content:
        return None
    left, top, right, bottom = _LEGACY_MEASURE_DRAW.multiline_textbbox(
        (0, 0), content, font=font, spacing=4, align='left',
    )
    return right - left, bottom - top, (left, top)


def __draw_legacy_cell_text(draw, rec_pos, content, font, align, fill):
    block = __legacy_text_block(font, content)
    if block is None:
        draw.text(get_content_pos(rec_pos, content, font, align), content, font=font, fill=fill)
        return
    width, height, (left, top) = block
    x, y = __legacy_block_pos(rec_pos, width, height, align)
    draw.multiline_text((x - left, y - top), content, font=font, fill=fill, spacing=4, align='left')


def get_font(font_path:str=None, font_size:int=20) -> ImageFont.FreeTypeFont:
    """
    Returns a font object based on the given font path and font size.
    :param font_path: (str) The path to the font file. Default is None, which means the bundled font
        (Noto Sans SC, GBK subset) is used instead of guessing a system font.
    :param font_size: (int) The size of the font to be returned. Default is 20.
    :return: (PIL.ImageFont.FreeTypeFont) The font object.
    :raises FontNotFoundError: The font file does not exist or cannot be loaded.
    """
    return load_font(resolve_font_path(font_path), font_size)


def generate_table_rec_coord(row_num:int, col_num:int, start_pos:list, margin:int=3, cell_width:int=150, cell_height:int=50,
                           col_width_dict:dict={}, row_height_dict:dict={}, cell_merge_dict:dict={}):
    """
    Generate the coordinates of each cell of the table.

    :param row_num: Number of rows in the table.
    :param col_num: Number of columns in the table.
    :param start_pos: Starting coordinate of the table in the image.
    :param margin: Space between cells of the table. Default is 3.
    :param cell_width: Width of each cell. Default is 150.
    :param cell_height: Height of each cell. Default is 50.
    :param col_width_dict: Specify the width of individual columns. For example,
        {0: 200} specifies the width of first column as 200. Columns without a specified width use the default width 150.
    :param row_height_dict: Specify the height of individual rows. For example,
        {1: 80} specifies the height of second row as 80. Rows without a specified height use the default height 50.
    :param cell_merge_dict: Information on merging cells. For example,
        {'0-0': [1,0], '0-1': [0, 2]} indicates that the cell at coordinate [0,0] needs to be merged,
        by merging 1 row downward and 0 columns to the right (i.e., not merging columns);
        The cell at coordinate [0,1] needs to be merged, by merging 0 rows downward and 1 column to the right.
    """
    rec_pos_list, table_pos, _ = __table_layout(
        row_num, col_num, start_pos, margin, cell_width, cell_height,
        col_width_dict, row_height_dict, cell_merge_dict,
    )
    return rec_pos_list, table_pos


def __table_layout(row_num, col_num, start_pos, margin=3, cell_width=150, cell_height=50,
                   col_width_dict={}, row_height_dict={}, cell_merge_dict={}, anchors=None, covered=None):
    """按物理行列计算可见格矩形，同时返回与矩形一一对应的锚点。"""
    if anchors is None:
        anchors, covered = resolve_merges(row_num, col_num, cell_merge_dict, allow_sequential_index=False)

    def combined_size(index, span, default, sizes):
        if span == 0:
            return sizes.get(index, default)
        return sum(sizes.get(i, default) for i in range(index, index + span + 1)) + margin * span

    def axis_start(index, start, default, sizes):
        # 保留旧坐标公式的求和顺序，小数宽高的舍入也会影响矩形边缘的像素。
        return start + sum(sizes.get(i, default) + margin for i in range(index))

    visible_coords = [(i, j) for i in range(row_num) for j in range(col_num) if (i, j) not in covered]
    rec_pos_list = []
    max_x, max_y = 0, 0
    for i, j in visible_coords:
        down, right = anchors[i, j]
        x0 = axis_start(j, start_pos[0], cell_width, col_width_dict)
        y0 = axis_start(i, start_pos[1], cell_height, row_height_dict)
        x1 = x0 + combined_size(j, right, cell_width, col_width_dict)
        y1 = y0 + combined_size(i, down, cell_height, row_height_dict)
        max_x = max(max_x, x1)
        max_y = max(max_y, y1)
        rec_pos_list.append([x0, y0, x1, y1])
    table_pos = [start_pos[0]-margin, start_pos[1]-margin, max_x+margin, max_y+margin]
    return rec_pos_list, table_pos, visible_coords

def __process_title_footnote(title_or_footnote:list, default_align:str, default_font_size:int, default_height:int, default_color:str) -> list:
    result_list = []
    for idx, item in enumerate(title_or_footnote):
        content_dict = item.copy()
        content_dict['font_size'] = content_dict.get('font_size', default_font_size) if idx == 0 else content_dict.get('font_size', default_font_size-10)
        content_dict['color'] = content_dict.get('color', default_color)
        content_dict['align'] = content_dict.get('align', default_align)
        content_dict['height'] = content_dict.get('height', default_height) if idx == 0 else content_dict.get('height', default_height-20)
        result_list.append(content_dict)
    return result_list

def __get_max_width_title_footnote(title_list:list, footnote_list:list, font_path:str) -> int:
    max_width = 0
    for title in title_list:
        title_font = load_font_cached(font_path, title['font_size'])
        max_width = max(max_width, title_font.getbbox(title['content'])[2])
    for footnote in footnote_list:
        footnote_font = load_font_cached(font_path, footnote['font_size'])
        max_width = max(max_width, footnote_font.getbbox(footnote['content'])[2])
    return max_width

def __get_data_info(data_dict:dict, key:str, i, j, v_default, v_type):
    if type(data_dict.get(key, v_default)) == v_type:
            result = data_dict.get(key, v_default)
    elif data_dict[key].get(f'{i}-{j}', None):
        result = data_dict[key].get(f'{i}-{j}')
    elif data_dict[key].get(f'r{i}', None):
        result = data_dict[key].get(f'r{i}')
    elif data_dict[key].get(f'c{j}', None):
        result = data_dict[key].get(f'c{j}')
    else:
        result = v_default
    return result


def __calculate_cell_width_height(cells, font_path, anchors):
    """记录可见表头格和数据格所占的物理行列及含内边距的文字尺寸。"""
    widths, heights = [], []
    for (i, j), content, font_size in cells:
        font = load_font_cached(font_path, font_size)
        block = __legacy_text_block(font, content)
        if block is None:
            width, height = font.getbbox(content)[2:]
        else:
            width, height, _ = block
        down, right = anchors[i, j]
        widths.append((j, right, width + 20))
        heights.append((i, down, height + 20))
    return widths, heights


def __legacy_sizes(requirements, default, overrides, label, issues, margin):
    measured = {}
    merged = []
    for start, span, required in requirements:
        if span:
            merged.append((range(start, start + span + 1), required))
        else:
            measured[start] = max(measured.get(start, 0), required)
    sizes = {idx: max(default, size) for idx, size in measured.items()}

    def available(indices):
        return sum(sizes.get(idx, default) for idx in indices) + margin * (len(indices) - 1)

    # 先确定普通行列尺寸，再将合并格缺少的部分均摊到它跨过的每一行或列。
    for indices, required in merged:
        shortfall = required - available(indices)
        if shortfall > 0:
            increase = math.ceil(shortfall / len(indices))
            for idx in indices:
                sizes[idx] = sizes.get(idx, default) + increase

    for idx, size in overrides.items():
        if idx in measured and size < measured[idx]:
            issues.add('尺寸不足', f'{label}[{idx}] = {size} 小于内容所需的 {measured[idx]}，采用用户设置')
        sizes[idx] = size
    if overrides:
        for indices, required in merged:
            if available(indices) < required:
                issues.add('尺寸不足', f'{label}[{indices.start} 至 {indices.stop - 1}] 合计含间距小于内容所需的 {required}，采用用户设置')
    return sizes


def __render_layout_scope(name):
    if not isinstance(name, str) or name not in ('basic', 'raqm'):
        raise ValueError(f"layout_engine 应为 'basic' 或 'raqm'，收到 {name!r}")
    return layout_engine_scope(name)


def generate_table_pic(row_num:int, col_num:int, title_list:list, header_dict:dict, data_dict:dict, img_path:str=None, footnote_list:list=[],
                       cell_width:int=150, cell_height:int=50,  col_width_dict:dict={}, row_height_dict:dict={}, cell_merge_dict:dict={},
                       table_margin:int=20, pic_bk_color='#FFFFFF', table_line_color='#E8EAED', font_path:str=None, *, layout_engine: str = 'basic'):
    """
    Generate the table picture.
    :param row_num: int，Number of rows in the table.
    :param col_num: int，Number of columns in the table.
    :param title_list: list, set the title information. Multiple titles can be set, and the information for each title stores in a dict. Example:
        [{'content': 'I am the main title'}, {'content': 'I am the subtitle'}]
        In this example, there are two titles. You can also specify the font size, color, alignment, and height for each title. For example:
        [{'content': 'I am the main title', 'font_size': 40, 'color': '#000000', 'align': 'center', 'height': 100}, {'content': 'I am the subtitle', 'align':'right'}]
        In this example, the main title has a custom font size, color, alignment, and height. The subtitle has a custom alignment.
        'content' is a required key, other keys are optional. The default font size for the main title is 40, and 30 for the subtitle.
        The default height for the main title is 80, and 60 for the subtitle. The color is black, alignment is centered by default for all titles.
    :param header_dict: dict, set the information for the table header.
        Example 1: {'content': ['Header1', 'Header2', 'Header3']}
        In this example, there are 3 headers for the table. It doesn't mean you must have 3 columns, because you can combine the multiple columns as one header.
        The font size is 30, background color is '#CCD6EB', text color is black ('#000000'), and alignment is centered by default.

        Example 2: {'content': ['Header1', 'Header2', 'Header3'], 'font_size': 35, 'bk_color': '#000000', 'fore_color': '#FFFFFF', 'align': 'left'}
        In this example, it specifies the font size is 35, the background color is black, text color is white, and the alignment is left-aligned.

        If you like, you can specifies the particula header's font size, background color, text color, and alignment. For example:
        {'content': ['Header1', 'Header2', 'Header3'], 'bk_color': {0:'#FF0000',2:'#00FF00'}, 'fore_color': {1:'#0000FF'}, 'align': {1:'right'}}
        It specifies the first header's background color is red, and third header's background color is green. The other header's background color is '#CCD6EB' by default.
        The text color of the second header is blue, and other headers have a default text color of black ('#000000'). The alignment of the second header is right-aligned,
        other headers have a default alignment of centered.
    :param data_dict: dict, Set the information for the data content of the table.
        Example 1: {'content': [['A001', '123', '456'], ['A002', '234', '345']]}
        数据按物理行给出，每行可只列可见格，也可按物理列填写，并用 None 等值占住被覆盖的位置。
        可见格的内容须为字符串。整行被覆盖时应保留空行或整宽占位行。

        Like the header_dict, you can also specify the font size, background color, text color and the alignment for each row, column, even the cell.
        Example 2: {'content': [['A001', '123', '456'], ['A002', '234', '345']], 'bk_color': '#FFFFFF', 'fore_color': '#000000', 'align': 'right'}
        It specify the all data cell's background color is white, the text color is black, and the alignment is right-aligned.

        Example 3: {'content': [['A001', '123', '456'], ['A002', '234', '345']], 'bk_color': {'r0': '#FFFF00'}, 'fore_color': {'c1':'#00FF00'}, 'align': {'1-2':'left'}}
        第一行数据的背景为黄色，第二列的文字为绿色，第二行数据、第三列的单元格 ('1-2') 左对齐。
    :param img_path: Set the path for saving the image. If none then the image will not be saved.
    :param footnote_list: list, Optional parameter. Set the footnote information. The structure is the same as title_info. The default alignment
        is right-aligned, font size is 30, and height is 80 by default.
    :param cell_width: int, Optional parameter. Set the width of each cell. The default is 150.
    :param cell_height: int, Optional parameter. Set the height of each cell. The default is 50.
    :param col_width_dict: dict, Specify the width of individual columns. For example, {0: 200} specifies the width of the first column as 200.
        Other columns use the width specified by the parameter cell_width.

    :param row_height_dict: dict, Specify the height of individual rows. For example, {1: 80} specifies the height of the second row as 80.
        Other rows use the height specified by the parameter cell_height.

    :param cell_merge_dict: dict, contains the information of merging cells. For example, {'0-0': [1,0], '0-1': [0, 2]} indicates that the cell at coordinate [0,0] needs to be merged,
        by merging 1 row downward and 0 columns to the right (i.e., not merging columns); the cell at coordinate [0,1] needs to be merged, by merging
        0 rows downward and 1 column to the right.
    :param pic_bk_color: str, optional parameter. Set the background color of the picture, default value is '#FFFFFF'.
    :param table_line_color: str, optional parameter. Set the line color of the table, default value is '#E8EAED'.
    :param font_path: str, optional parameter. The font file used for all the text (title, header, data, footnote).
        Default is None, which means the bundled font (Noto Sans SC, GBK subset; covers Chinese, English and common symbols) is used.
        Other scripts (e.g. Korean, emoji) require a font file that contains them, otherwise MissingGlyphError is raised.
    :param layout_engine: 仅限关键字，默认 'basic'。选择 'raqm' 需要当前 Pillow 支持 raqm。
    :raises FontNotFoundError: The font file does not exist or cannot be loaded.
    :raises MissingGlyphError: The font does not contain some of the characters to be rendered.
    """
    with __render_layout_scope(layout_engine):
        return __generate_table_pic(row_num, col_num, title_list, header_dict, data_dict, img_path, footnote_list,
                                    cell_width, cell_height, col_width_dict, row_height_dict, cell_merge_dict,
                                    table_margin, pic_bk_color, table_line_color, font_path)


def __generate_table_pic(row_num, col_num, title_list, header_dict, data_dict, img_path, footnote_list,
                         cell_width, cell_height, col_width_dict, row_height_dict, cell_merge_dict,
                         table_margin, pic_bk_color, table_line_color, font_path):
    # Resolve the font file (None -> bundled font) and make sure it covers every character before drawing anything
    font_path = resolve_font_path(font_path)
    issues = WarningCollector()
    normalized = {}
    layout = validate_generate_table_pic(row_num, col_num, title_list, header_dict, data_dict, footnote_list,
                                         cell_merge_dict, collector=issues, normalized=normalized)
    col_width_dict = _validate_size_dict(col_width_dict, col_num, 'col_width_dict', issues)
    row_height_dict = _validate_size_dict(row_height_dict, row_num, 'row_height_dict', issues)
    title_list, footnote_list = normalized['title_list'], normalized['footnote_list']
    header_dict, data_dict = normalized['header_dict'], normalized['data_dict']
    header_row = layout['header_row']
    __default_header_font_size = 30
    __default_data_font_size = 20
    header_sizes = header_dict.get('font_size', __default_header_font_size)
    header_cells = []
    for idx, (coord, content) in enumerate(zip(layout['header_cells'], header_dict['content'])):
        font_size = header_sizes.get(idx, __default_header_font_size) if isinstance(header_sizes, dict) else header_sizes
        header_cells.append((coord, content, font_size))
    data_cells = []
    for i, coords in layout['data_cells'].items():
        row = data_dict['content'][i - header_row]
        full_width = len(row) == col_num
        for index, coord in enumerate(coords):
            content = row[coord[1] if full_width else index]
            font_size = __get_data_info(data_dict, 'font_size', i - header_row, coord[1], __default_data_font_size, int)
            data_cells.append((coord, content, font_size))
    check_font_coverage({font_path: [item['content'] for item in title_list] + [item['content'] for item in footnote_list]
                                    + [content for _, content, _ in chain(header_cells, data_cells)]})
    # Define default values
    __default_title_font_size = 40
    __default_footnote_font_size = 30
    __default_title_height = 80
    __default_footnote_height = 60
    __default_header_bk_color = '#CCD6EB'
    __default_title_color = '#000000'
    __default_footnote_color = '#000000'
    __default_title_align = 'center'
    __default_footnote_align = 'right'

    # Calculate the width for each column and the height for each row
    margin = 3
    measured_widths, measured_heights = __calculate_cell_width_height(
        chain(header_cells, data_cells), font_path, layout['anchors'],
    )
    calc_col_width_dict = __legacy_sizes(measured_widths, cell_width, col_width_dict, '列宽', issues, margin)
    calc_row_height_dict = __legacy_sizes(measured_heights, cell_height, row_height_dict, '行高', issues, margin)
    if issues:
        warnings.warn(issues.message(), TablePicWarning, stacklevel=3)

    color_white = '#FFFFFF'
    color_black = '#000000'

    title_list = __process_title_footnote(title_list, __default_title_align, __default_title_font_size, __default_title_height, __default_title_color)
    footnote_list = __process_title_footnote(footnote_list, __default_footnote_align, __default_footnote_font_size, __default_footnote_height, __default_footnote_color)
    total_title_height = sum([title['height'] for title in title_list])
    total_footnote_height = sum([footnote['height'] for footnote in footnote_list])
    max_title_footnote_width = __get_max_width_title_footnote(title_list, footnote_list, font_path)
    cell_pos_list, table_pos, visible_coords = __table_layout(
        row_num, col_num, [table_margin, total_title_height], margin, cell_width, cell_height,
        calc_col_width_dict, calc_row_height_dict, cell_merge_dict, layout['anchors'], layout['covered'],
    )

    # if the title is longer the table, need to adjust the table pos.
    if table_pos[2] < max_title_footnote_width:
        diff = (max_title_footnote_width - table_pos[2]) // 2 + 5
        for rect in cell_pos_list:
            rect[0] += diff
            rect[2] += diff
        table_pos[0] += diff
        table_pos[2] += diff
    rect_of = dict(zip(visible_coords, cell_pos_list))

    pic_width = max(table_pos[2], max_title_footnote_width) + table_margin
    pic_height = table_pos[3] + table_margin + total_footnote_height

    image = Image.new('RGB', (pic_width, pic_height), pic_bk_color)
    draw = ImageDraw.Draw(image)
    draw.rectangle(table_pos, fill=table_line_color)

    # Draw Title
    tp_dict = {}
    for idx, title in enumerate(title_list):
        title_rec_coord = [0, tp_dict.get(idx-1, 0), pic_width, title['height'] + tp_dict.get(idx-1, 0)]
        tp_dict[idx] = title_rec_coord[3]
        title_font = load_font_cached(font_path, title['font_size'])
        title_coord = get_content_pos(title_rec_coord, title['content'], title_font, title['align'])
        draw.text(title_coord, title['content'], font=title_font, fill=title['color'])

    # Draw Header
    for idx, (coord, header_content, font_size) in enumerate(header_cells):
        header_rec_pos = rect_of[coord]
        header_font = load_font_cached(font_path, font_size)
        header_align = header_dict.get('align', 'center')
        if isinstance(header_align, dict):
            header_align = header_align.get(idx, 'center')
        draw.rectangle(header_rec_pos, fill=header_dict.get('bk_color', __default_header_bk_color)) \
            if type(header_dict.get('bk_color', __default_header_bk_color)) == str \
            else draw.rectangle(header_rec_pos, fill=header_dict['bk_color'].get(idx, __default_header_bk_color))
        header_fore_color = header_dict.get('fore_color', color_black) \
            if type(header_dict.get('fore_color', color_black)) == str \
            else header_dict['fore_color'].get(idx, color_black)
        __draw_legacy_cell_text(draw, header_rec_pos, header_content, header_font, header_align, header_fore_color)

    # Draw Data
    for (i, j), data_content, font_size in data_cells:
        data_row = i - header_row
        data_rec_coord = rect_of[i, j]
        data_rec_bk_color = __get_data_info(data_dict, 'bk_color', data_row, j, color_white, str)
        draw.rectangle(data_rec_coord, fill=data_rec_bk_color)
        data_font = load_font_cached(font_path, font_size)
        data_align = __get_data_info(data_dict, 'align', data_row, j, 'center', str)
        data_fore_color = __get_data_info(data_dict, 'fore_color', data_row, j, color_black, str)
        __draw_legacy_cell_text(draw, data_rec_coord, data_content, data_font, data_align, data_fore_color)

    # Draw footnote
    tp_dict = {-1: table_pos[3] + table_margin}
    for idx, footnote in enumerate(footnote_list):
        footnote_rec_coord = [0, tp_dict[idx-1], pic_width, footnote['height'] + tp_dict[idx-1]]
        tp_dict[idx] = footnote_rec_coord[3]
        footnote_font = load_font_cached(font_path, footnote['font_size'])
        footnote_coord = get_content_pos(footnote_rec_coord, footnote['content'], footnote_font, footnote['align'])
        draw.text(footnote_coord, footnote['content'], font=footnote_font, fill=footnote['color'])
    if img_path:
        image.save(img_path)
    else:
        return image


def combine_multiple_pic(combine_path:str, path_list:list=None, img_list:list=None, pic_bk_color:str='#FFFFFF'):
    """
    Combine multiple pictures into one
    :param pic_path_list: list, the list of picture's path
    :param combine_pic_path: str, the path of combined picture
    """
    total_width = 0
    total_height = 0
    if path_list is None and img_list is None:
        raise Exception('Please specify the path_list or img_list!')
    elif path_list:
        img_list = []
        for path in path_list:
            img = Image.open(path)
            img_list.append(img)
            total_width = max(total_width, img.width)
            total_height += img.height
    elif img_list:
        total_width = max([img.width for img in img_list])
        total_height = sum([img.height for img in img_list])

    combine_img = Image.new('RGB', (total_width, total_height), pic_bk_color)
    start_height = 0
    for img in img_list:
        combine_img.paste(img, ((total_width-img.width)//2, start_height))
        start_height += img.height
    combine_img.save(combine_path)

# ---------------------------------------------------------------------------------------------------------
# 以下为 2024年3月 重新设计逻辑，新开发的代码。为了保证之前使用 generate_table_pic 函数的兼容，
# 暂时不对之前的代码逻辑做进一步的修改即优化。
# ---------------------------------------------------------------------------------------------------------

def __convert_hex_to_rgba(hex_color:str) -> tuple:
    """
   将十六进制的颜色转换为RGBA格式
    """
    hex_color = hex_color.lstrip('#')
    if len(hex_color) == 3:
        hex_color = ''.join(digit * 2 for digit in hex_color)
    return tuple(int(hex_color[i:i + 2], 16) for i in (0, 2, 4)) + (255,)  # Add alpha channel

def __replace_png_color_resize(png_path:str, replace_color:str, new_size:tuple, target_color:str='#000000') -> Image:
    """
    将PNG文件中的目标颜色替换为替换颜色。
    """
    image = np.array(Image.open(png_path))
    target_color = __convert_hex_to_rgba(target_color)
    replace_color = __convert_hex_to_rgba(replace_color)
    target_pixels = np.all(image == target_color, axis=-1)
    image[target_pixels] = replace_color
    return Image.fromarray(image).resize(new_size)

def __generate_percent_icon(percent:float, color:str, size:tuple=(40, 40)) -> Image:
    """
    创建一个表示百分比值的图标。
    :param percent: 百分比值
    :param color: 颜色
    :param size: 图标的尺寸
    """
    __inser_size = 150
    image = Image.new("RGBA", (__inser_size, __inser_size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse([0, 0, __inser_size, __inser_size], fill='#FFFFFF', outline='#000000', width=3)
    draw.pieslice([0, 0, __inser_size, __inser_size], 0-90, 360 * percent-90, fill=color)
    return image.resize(size)


@functools.lru_cache(maxsize=512)
def __get_icon_image(icon_config:str, icon_size:int=40):
    """
    根据图标属性获取图标的Image对象。结果只取决于参数，相同的 (图标属性, 尺寸) 在进程内只生成一次。
    """
    try:
        name, color = icon_config.split('@')
    except ValueError:
        raise ValueError(f'icon_config 格式应为“名称@颜色”，收到 {icon_config!r}') from None
    name = name.strip().lower()
    color = color.strip()
    if not name:
        raise ValueError(f'图标名不能为空，收到 {icon_config!r}')
    if not color:
        raise ValueError(f'图标颜色不能为空，收到 {icon_config!r}')
    aliases = {'cicle_neutral': 'circle_neutral'}
    name = aliases.get(name, name)
    if name.startswith('percent') and '_' in name:
        try:
            # 沿用原来的数值段，避免额外的下划线改变已有图标的百分比。
            percent = float(name.split('_')[1])
        except ValueError:
            raise ValueError(f'百分比图标应为 percent_<数值>（例如 percent_36 或 percent_36.5），收到 {icon_config!r}') from None
        if not math.isfinite(percent):
            raise ValueError(f'百分比应为有限数值，收到 {icon_config!r}')
        return __generate_percent_icon(percent / 100, color, (icon_size, icon_size))

    root_path = os.path.join(os.path.dirname(__file__), 'assets')
    safe_name = os.path.basename(name) == name and '/' not in name and '\\' not in name and name not in ('.', '..')
    icon_path = os.path.join(root_path, f'{name}.png')
    if not safe_name or not os.path.isfile(icon_path):
        with os.scandir(root_path) as entries:
            names = sorted(entry.name[:-4] for entry in entries if entry.name.endswith('.png') and entry.is_file())
        names.append('percent_<百分比数值>')
        raise ValueError(f'未知图标“{name}”，可用图标有：{"、".join(names)}')
    return __replace_png_color_resize(icon_path, color, (icon_size, icon_size))


def __get_default_config():
    """
    获取必须参数的默认配置
    """
    return {
        'title_font_size': 40,      # 标题字体大小
        'footnote_font_size': 20,   # 脚注字体大小
        'cell_font_size': 20,       # 表格内容字体大小
        'title_align': 'center',    # 标题对齐方式
        'footnote_align': 'left',   # 脚注对齐方式
        'cell_align': 'center',     # 表格内容对齐方式
        'back_color': '#ffffff',    # 背景颜色(白色)
        'fore_color': '#000000',    # 字体颜色(黑色)
        'newline_margin_rate': 0.2, # 换行内容的间距比例（相对于内容高度）
        'title_padding_t': 50,      # 标题的上方间距（像素）
        'title_padding_b': 10,      # 标题的下方间距（像素）
        'title_padding_h': 80,      # 标题的水平间距（像素）
        'footnote_padding_t': 10,   # 脚注的上方间距（像素）
        'footnote_padding_b': 30,   # 脚注的下方间距（像素）
        'footnote_padding_h': 50,   # 脚注的水平间距（像素）
        'cell_padding_h': 20,       # 单元格内容与边框的水平间距（像素）
        'cell_padding_v': 10,       # 单元格内容与边框的垂直间距（像素）
        'table_padding': 30,        # 表格的外边框与图片之间的间距（像素）
    }

def __get_content_size(font:ImageFont.FreeTypeFont, content:str, new_line_flag:bool=True) -> list:
    """
    获取文本内容在指定字体下的宽度和高度
    :param font: 字体对象
    :param content: 文本内容
    :param new_line_flag: 是否考虑文本中的换行符
    :return: [width, height, y_adjust], 其中 y_adjust 为文本内容在指定字体下的垂直偏移量
    """
    if new_line_flag:
        size_list = []
        for item in content.split('\n'):
           bbox = font.getbbox(item)
           size_list.append([bbox[2], bbox[3]-bbox[1], -bbox[1]])
        return size_list
    else:
        bbox = font.getbbox(content)
        return [bbox[2], bbox[3]-bbox[1], -bbox[1]]

def __get_empty_line_size(font_path, font):
    """按当前字体的参考字确定空行的高度和垂直偏移。"""
    mapped = codepoints(font_path)
    if mapped is not None:
        for char in '国Ag':
            if ord(char) in mapped:
                _, height, offset = __get_content_size(font, char, new_line_flag=False)
                if height > 0:
                    return [0, height, offset]
    ascent, descent = font.getmetrics()
    return [0, ascent + descent, 0]


def __get_cell_content_width_height(content_size:list, newline_margin_rate:float, cell_padding_h:int, cell_padding_v:int, icon_config:str=None) -> list:
    """
    计算单元格文本内容大小的宽度和高度，考虑内容在单元格内的水平、垂直间距；以及内容有换行的情况
    :param content_size: 内容的大小列表，单个元素格式为[width, height, y_adjust]
    :param newline_margin_rate: 换行内容的间距比例（相对于内容高度）
    :param cell_padding_h: 单元格的水平间距
    :param cell_padding_v: 单元格的垂直间距
    :param icon_config: 单元格的图标属性
    :return [width, height]: 该内容的最大的宽度和累计的高度
    """
    # 宽度取换行内容的最大宽度（考虑水平间距），高度为累计的高度（考虑垂直间距）
    width = max(size[0] + 2 * cell_padding_h for size in content_size)
    height = sum(size[1] for size in content_size) + cell_padding_v * 2
    __newline_margin = math.ceil(content_size[0][1] * newline_margin_rate) if content_size else 0
    if len(content_size) > 1:
        height += (len(content_size) - 1) * __newline_margin
    # 单元格高度不足 20 像素时，图标不额外占用列宽。
    if icon_config:
        width += max(height - 20, 0)
    return [width, height]

def __get_content_coord(rec_coord:list, content_size:list, align_h:str='center', align_v:str='center', x_adjust:int=0, y_adjust:int=0):
    """
    计算文本内容在给定矩形框内不同对齐方式下的坐标，支持直接对x、y轴坐标进行调整。
    :param rec_size: 矩形框的大小，格式为[左上角x, 左上角y, 右下角x, 右下角y]
    :param content_size: 内容的大小，格式为[宽度, 高度, y轴调整量]
    :param align_h: 水平对齐方式，取值为['left', 'center', 'right']，默认为'center'
    :param align_v: 垂直对齐方式，取值为['top', 'center', 'bottom']，默认为'center'
    :param x_adjust: 额外的水平偏移量，默认为0
    :param y_adjust: 额外的垂直偏移量，默认为0
    :return: 内容在单元格内的坐标[x, y]
    """
    __rec_width = rec_coord[2] - rec_coord[0]
    __rec_height = rec_coord[3] - rec_coord[1]

    # 创建一个字典来映射对齐字符串到计算逻辑
    h_align_map = {
        'left': lambda w, m: rec_coord[0] + m + x_adjust,
        'center': lambda w, m: int(rec_coord[0] + (__rec_width - w) / 2) + x_adjust,
        'right': lambda w, m: rec_coord[2] - w - m + x_adjust,
    }
    v_align_map = {
        'top': lambda h, m: rec_coord[1] + m + y_adjust,
        'center': lambda h, m: int(rec_coord[1] + (__rec_height - h) / 2) + y_adjust,
        'bottom': lambda h, m: rec_coord[3] - h - m + y_adjust,
    }
    return [h_align_map[align_h](content_size[0], 5), v_align_map[align_v](content_size[1], 5) + content_size[2]]


def __get_multiline_content_icon_coord(rec_coord:list, content_size:list, newline_margin_rate:float, align_h:str, align_v:str, icon_size:int):
    """
    计算含换行符的文本内容，以及含图标的情形，在给定矩形框内不同对齐方式下的坐标。
    :param rec_size: 矩形框的大小，格式为[左上角x, 左上角y, 右下角x, 右下角y]
    :param content_size: 内容的大小，格式为[宽度, 高度, y轴调整量]
    :param align_h: 水平对齐方式，取值为['left', 'center', 'right']，默认为'center'
    :param align_v: 垂直对齐方式，取值为['top', 'center', 'bottom']，默认为'center'
    :param icon_size: 图标的大小
    :return: dict, 文本内容，图标在单元格内的坐标[x, y]
    """
    # TODO: 未来待优化，目前图标与文本内容间隔设定为5个像素
    icon_adjust = icon_size + 5 if icon_size > 0 else 0
    # 如果只有一行，则直接调用 __get_content_coord
    if len(content_size) == 1:
        content_icon_size = [content_size[0][0] + icon_adjust, content_size[0][1], content_size[0][2]]
        x, y = __get_content_coord(rec_coord, content_icon_size, align_h, align_v)
        return {
            'content': [x, y],
            'icon': [x + content_size[0][0]+5, math.ceil((rec_coord[3]+rec_coord[1])/2-icon_size/2)]
        }
    else:
        content_coord_list = []
        __max_width = max([__size[0] for __size in content_size])
        __newline_margin = math.ceil(content_size[0][1] * newline_margin_rate)
        __max_height = sum([__size[1] for __size in content_size]) + __newline_margin * (len(content_size) - 1)
        __global_coord = __get_content_coord(rec_coord, [__max_width + icon_adjust, __max_height, 0], align_h, align_v)
        for __size in content_size:
            content_coord_list.append([
                __global_coord[0] + math.ceil((__max_width - __size[0]) / 2),
                __global_coord[1] + __size[2]
            ])
            __global_coord[1] += __size[1] + __newline_margin
        return {
            'content': content_coord_list,
            # 图标的纵坐标直接按照矩形框计算
            'icon': [__global_coord[0] + __max_width + 5, math.ceil((rec_coord[3]+rec_coord[1])/2-icon_size/2)]
        }

def __process_title_attribute(font_path:str, title_list:list, default_config:dict):
    """
    处理标题的属性，每个标题都包括以下属性，若标题中未指定属性，则取默认值：
        - 字体文件路径
        - 字体大小
        - 字体颜色
        - 水平对齐方式
        - 垂直方向顶部的间距大小
        - 垂直方向底部的间距大小
        - 水平方向的间距大小（设置单侧）
        - x轴的偏移量
    :param title_list: 标题列表
    :param default_config: 默认配置
    :return: title_attribute_dict, key为标题的索引，value为标题的属性字典
    """
    title_attribute_dict = {}
    __attribute_list = [
        ['font_path', font_path],
        ['font_size', default_config['title_font_size']],
        ['color', default_config['fore_color']],
        ['align', default_config['title_align']],
        ['padding_t', default_config['title_padding_t']],
        ['padding_b', default_config['title_padding_b']],
        ['padding_h', default_config['title_padding_h']],
        ['x_offset', 0]
    ]
    for idx, title in enumerate(title_list):
        # 显式写成 None 的属性（如 font_path=None）与未指定同样处理，取默认值
        title_attribute_dict[idx] = dict([[__attr[0], __coalesce_list([title.get(__attr[0]), __attr[1]])] for __attr in __attribute_list])
    return title_attribute_dict

def __process_footnote_attribute(font_path:str, footnote_list:list, default_config:dict):
    """
    处理标题的属性，每个脚注都包括以下属性，若标题中未指定属性，则取默认值：
        - 字体文件路径
        - 字体大小
        - 字体颜色
        - 水平对齐方式
        - 垂直方向顶部的间距大小
        - 垂直方向底部的间距大小
        - 水平方向的间距大小（设置单侧）
        - x轴的偏移量
    :param title_list: 标题列表
    :param default_config: 默认配置
    :return: footnote_attribute_dict, key为标题的索引，value为标题的属性字典
    """
    footnote_attribute_dict = {}
    __attribute_list = [
        ['font_path', font_path],
        ['font_size', default_config['footnote_font_size']],
        ['color', default_config['fore_color']],
        ['align', default_config['footnote_align']],
        ['padding_t', default_config['footnote_padding_t']],
        ['padding_b', default_config['footnote_padding_b']],
        ['padding_h', default_config['footnote_padding_h']],
        ['x_offset', 30]
    ]
    for idx, footnote in enumerate(footnote_list):
        # 显式写成 None 的属性（如 font_path=None）与未指定同样处理，取默认值
        footnote_attribute_dict[idx] = dict([[__attr[0], __coalesce_list([footnote.get(__attr[0]), __attr[1]])] for __attr in __attribute_list])
    return footnote_attribute_dict



def __get_title_footnote_size(title_list:list, title_attribute_dict:dict) -> list:
    """
    计算标题和脚注的大小
    :param font_path: 字体路径
    :param title_list: 标题列表
    :param title_attribute_dict: 标题属性字典
    :return: list: title_content_size, title_rectangle_size。标题的内容大小列表，标题的矩形框大小列表
    """
    title_content_size, title_rectangle_size = [], []
    for idx, title in enumerate(title_list):
        __font = load_font_cached(title_attribute_dict[idx]['font_path'], title_attribute_dict[idx]['font_size'])
        __size = __get_content_size(__font, title['content'], new_line_flag=False)
        title_content_size.append(__size)
        title_rectangle_size.append([
            __size[0] + 2 * title_attribute_dict[idx]['padding_h'],
            __size[1] + title_attribute_dict[idx]['padding_t'] + title_attribute_dict[idx]['padding_b']
        ])
    return title_content_size, title_rectangle_size


def __get_title_footnote_coord(pic_width:int, y_start:int, content_size:list, rectangle_size:list, attribute_dict:dict) -> list:
    """
    计算标题和脚注内容的坐标位置
    :param pic_width: 图片宽度
    :param y_start: y坐标起始位置
    :param content_size: 内容大小列表
    :param rectangle_size: 矩形框大小列表
    :param attribute_dict: 属性字典
    :return: content_coord_list, y_start：内容坐标列表，y_start：y轴的结束位置
    """
    content_coord_list = []
    for __idx, __rectangle_size in enumerate(rectangle_size):
        __content_size = content_size[__idx]
        __retange_coord = [0, y_start, max(__rectangle_size[0], pic_width), __rectangle_size[1] + y_start]
        __content_coord = __get_content_coord(__retange_coord, __content_size, align_h=attribute_dict[__idx]['align'],
            x_adjust = attribute_dict[__idx]['x_offset'],
            # 因为上下间距不同导致的y轴位置的调整
            y_adjust=(attribute_dict[__idx]['padding_t']-attribute_dict[__idx]['padding_b'])/2)
        content_coord_list.append(__content_coord)
        y_start = __retange_coord[3]
    return content_coord_list, y_start

def __draw_title_footnote(draw:ImageDraw, content_coord_list:list, title_footnote_list:list, attribute_dict:dict):
    """
    绘制标题和脚注
    :param draw: ImageDraw对象
    :param content_coord_list: 内容坐标列表
    :param title_footnote_list: 标题和脚注列表
    :param attribute_dict: 属性字典
    """
    for idx, title in enumerate(title_footnote_list):
        draw.text(content_coord_list[idx], title['content'], fill=attribute_dict[idx]['color'],
            font=load_font_cached(attribute_dict[idx]['font_path'], attribute_dict[idx]['font_size']))

def __coalesce_list(lst):
    """
    获取列表中的第一个非空元素
    :param lst: 列表
    :return: 第一个非空元素
    """
    for item in lst:
        if item is not None:
            return item
    return None

def __process_table_attribute(font_path:str, row_num:int, col_num:int, cell_dict:dict, layout:dict, default_config:dict) -> dict:
    """
    处理表格单元格的属性。包括两部分：针对表格整体的属性，以及可以按单元格、列、行单独设置的属性的个性化设置属性。
    整体属性包括：
        - newline_margin_rate: 换行内容的行间距比例
        - pading_h: 单元格内容与左右边框的间距（设置单侧间距为多少）
        - pading_v: 单元格内容与上下边框的间距（设置单侧间距为多少）
    按照【单元格、列、行、全局默认】的顺序依次获取每个单元格的以下属性：
        - font_path: 文字内容的字体路径
        - font_size: 文字内容的字体大小
        - back_color: 单元格背景色
        - fore_color: 文字内容颜色
        - align_h: 文字内容的水平对齐方式
        - align_v: 文字内容的垂直对齐方式
    按照【单元格】指定单元的图标属性
        - icon_config: 单元格的图标属性
    :param row_num: 表格行数
    :param col_num: 表格列数
    :param cell_dict: 单元格内容格式字典
    :param layout: 校验得到的可见锚点、跨度和被覆盖位置
    :param default_config: 默认配置字典
    :return: table_attribute_dict, 表格属性以属性名为key返回属性值，个性化属性，以单元格坐标为key返回属性字典。
    """
    # 表格整体的属性
    table_attribute_dict = {
        'newline_margin_rate': cell_dict.get('newline_margin_rate', default_config['newline_margin_rate']),
        'padding_h': cell_dict.get('padding_h', default_config['cell_padding_h']),
        'padding_v': cell_dict.get('padding_v', default_config['cell_padding_v']),
        'cell_merge_dict': layout['anchors'],
        'skip_coord_list': layout['covered'],
    }
    content = cell_dict['content']
    is_grid = isinstance(content[0], list)
    defaults = {
        'font_path': font_path, 'font_size': default_config['cell_font_size'],
        'back_color': default_config['back_color'], 'fore_color': default_config['fore_color'],
        'align_h': default_config['cell_align'], 'align_v': default_config['cell_align'],
        'icon_config': None,
    }
    overrides = {}
    for name in defaults:
        value = cell_dict.get(name)
        if isinstance(value, dict):
            overrides[name] = value
        elif value is not None:
            defaults[name] = value

    for index, (i, j) in enumerate(layout['visible_order']):
        attributes = defaults.copy()
        if overrides:
            # 同一属性按单元格、列、行的优先级覆盖全表默认值，None 表示继承。
            keys = cell_keys(i, j, row_num, col_num, index)
            keys.extend((f'c{j}', f'c{j-col_num}', f'r{i}', f'r{i-row_num}'))
            for name, mapping in overrides.items():
                for key in keys:
                    value = mapping.get(key)
                    if value is not None:
                        attributes[name] = value
                        break
        attributes['content'] = content[i][j] if is_grid else content[index]
        if attributes['icon_config']:
            attributes['align_h'] = 'right'
        table_attribute_dict[f'{i}-{j}'] = attributes
    return table_attribute_dict



def __get_table_size(row_num:int, col_num:int, col_width_dict:dict, row_height_dict:dict, table_attribute_dict:dict, issues) -> list:
    """
    计算表格的大小
    :param row_num: 表格行数
    :param col_num: 表格列数
    :param col_width_dict: 用户自定义列宽字典
    :param row_height_dict: 用户自定义行高字典
    :param table_attribute_dict: 单元格属性字典
    :return: final_content_size_dict, final_row_height_dict, final_col_width_dict,
        前者为每个单元格的大小，后者为每一行的高度、每一列的宽度
    """
    final_content_size_dict, final_row_height_dict, final_col_width_dict = {}, dict([i, 0] for i in range(row_num)), dict([i, 0] for i in range(col_num))
    empty_line_sizes = {}
    for i in range(row_num):
        for j in range(col_num):
            __cell_coord = f'{i}-{j}'
            # 如果当前单元格是被合并的，则跳过
            if (i, j) in table_attribute_dict['skip_coord_list']:
                continue

            # 计算内容的大小
            cell = table_attribute_dict[__cell_coord]
            font_key = (cell['font_path'], cell['font_size'])
            font = load_font_cached(*font_key)
            __curr_size = __get_content_size(font, cell['content'])
            for index, line in enumerate(__curr_size):
                if line[1] == 0:
                    if font_key not in empty_line_sizes:
                        empty_line_sizes[font_key] = __get_empty_line_size(cell['font_path'], font)
                    __curr_size[index] = empty_line_sizes[font_key]
            __curr_width_height = __get_cell_content_width_height(__curr_size,
                table_attribute_dict['newline_margin_rate'], table_attribute_dict['padding_h'],
                table_attribute_dict['padding_v'], cell['icon_config'])
            final_content_size_dict[__cell_coord] = __curr_size

            # 处理合并单元格
            __row_combine, __col_combine = table_attribute_dict['cell_merge_dict'][i, j]
            # 计算每一行的最大高度、列的最大宽度，按照以下规则
            # 1. 没有合并的单元格参与行、列的最大高度、宽度计算
            # 2. 仅有按行合并的单元格，参与列最大宽度计算
            # 3. 仅有按列合并的单元格，参与行最大高度计算
            # 4. 既有行又有列合并的单元格，不参与计算
            if __row_combine + __col_combine == 0:
                final_row_height_dict[i] = max(final_row_height_dict[i], __curr_width_height[1]) # 行的高度
                final_col_width_dict[j] = max(final_col_width_dict[j], __curr_width_height[0]) # 列的宽度
            elif __row_combine > 0 and __col_combine == 0:
                final_col_width_dict[j] = max(final_col_width_dict[j], __curr_width_height[0]) # 列的宽度
            elif __row_combine == 0 and __col_combine > 0:
                final_row_height_dict[i] = max(final_row_height_dict[i], __curr_width_height[1]) # 行的高度

    # 考虑合并单元格的内容对行、列的大小影响。
    # 例如：0,1列有合并，则判断合并后的内容宽度是否小于0,1列的总宽度；若0,1列总宽度不满足，则0,1列都增加宽度。
    for (i, j), (__row_combine, __col_combine) in table_attribute_dict['cell_merge_dict'].items():
        if __row_combine == 0 and __col_combine == 0:
            continue
        # 合并单元格内容的宽度和高度
        __w, __h = __get_cell_content_width_height(final_content_size_dict[f'{i}-{j}'],
                                                   table_attribute_dict['newline_margin_rate'],
                                                   table_attribute_dict['padding_h'],
                                                   table_attribute_dict['padding_v'])
        # 合并行处理
        if __row_combine > 0:
            __combine_cell_height = sum(final_row_height_dict[i+t] for t in range(__row_combine +1 ))
            # 如果内容的高度大于合并后的高度，则每一行要分别增加高度
            if __h > __combine_cell_height:
                __diff_h = math.ceil((__h - __combine_cell_height) / (__row_combine + 1))
                for t in range(__row_combine + 1):
                    final_row_height_dict[i+t] += + __diff_h
        # 合并列处理
        if __col_combine > 0:
            __combine_cell_width = sum(final_col_width_dict[j+t] for t in range(__col_combine + 1))
            # 如果内容的宽度大于合并后的宽度，则每一列要分别增加宽度
            if __w > __combine_cell_width:
                __diff_w = math.ceil((__w - __combine_cell_width) / (__col_combine + 1))
                for t in range(__col_combine + 1):
                    final_col_width_dict[j+t] += __diff_w

    # 检查用户自定义列宽和行高是否满足内容的大小，若满足则使用用户自定义的列宽和行高，若不满足则使用计算的列宽和行高
    for __row, __height in row_height_dict.items():
        if __height > final_row_height_dict[__row]:
            final_row_height_dict[__row] = __height
        elif __height < final_row_height_dict[__row]:
            issues.add('尺寸不足', f'row_height_dict[{__row}] 行高为 {__height}，已采用所需行高 {final_row_height_dict[__row]}')
    for __col, __width in col_width_dict.items():
        if __width > final_col_width_dict[__col]:
            final_col_width_dict[__col] = __width
        elif __width < final_col_width_dict[__col]:
            issues.add('尺寸不足', f'col_width_dict[{__col}] 列宽为 {__width}，已采用所需列宽 {final_col_width_dict[__col]}')
    return final_content_size_dict, final_row_height_dict, final_col_width_dict

def __get_table_cell_coord(start_x_pos:int, start_y_pos:int, row_num:int, col_num:int, content_size_dict:dict, row_height_dict:dict, col_width_dict:dict, table_attribute_dict:dict,  line_width:int):
    content_icon_coord_list = []
    cell_retangle_list = []

    __y_pos = start_y_pos
    for i in range(row_num):
        __x_pos = start_x_pos
        __y_pos += row_height_dict[i-1] + line_width if i > 0 else 0
        for j in range(col_num):
            __cell_coord = f'{i}-{j}'
            # 单元格x轴坐标更新
            __x_pos += col_width_dict[j-1] + line_width if j > 0 else 0
            # 被合并的单元格跳过
            if content_size_dict.get(__cell_coord) is None:
                continue
            # 单元格矩形框的坐标
            __cell_rectange = [__x_pos, __y_pos, __x_pos + col_width_dict[j], __y_pos + row_height_dict[i]]
            # 获取合并单元格信息，若有合并单元格，调整宽度和高度
            __combine_row, __combine_col = table_attribute_dict['cell_merge_dict'][i, j]
            for idx in range(1, __combine_row+1):
                __cell_rectange[3] += row_height_dict[i+idx] + line_width
            for idx in range(1, __combine_col+1):
                __cell_rectange[2] += col_width_dict[j+idx] + line_width
            # 获取内容的坐标
            __content_icon_coord = __get_multiline_content_icon_coord(__cell_rectange, content_size_dict[__cell_coord],
                    table_attribute_dict['newline_margin_rate'], table_attribute_dict[__cell_coord]['align_h'],
                    table_attribute_dict[__cell_coord]['align_v'], table_attribute_dict['icon_size'] if table_attribute_dict[__cell_coord]['icon_config'] else 0)
            content_icon_coord_list.append(__content_icon_coord)
            cell_retangle_list.append(__cell_rectange)
    return cell_retangle_list, content_icon_coord_list

def __draw_table(draw:ImageDraw.Draw, image:Image, row_num:int, col_num:int, rectangle_coord_list:list, content_icon_coord_list:list, table_attribute_dict:dict):
    __cell_idx = 0
    for i in range(row_num):
        for j in range(col_num):
            __cell_coord = f'{i}-{j}'
            if table_attribute_dict.get(__cell_coord) is None:
                continue
            left, top, right, bottom = rectangle_coord_list[__cell_idx]
            __content_coord = content_icon_coord_list[__cell_idx]['content']
            if right > left and bottom > top:
                draw.rectangle((left, top, right - 1, bottom - 1), fill=table_attribute_dict[__cell_coord]['back_color'])
            __cell_content = table_attribute_dict[__cell_coord]['content']
            if len(__cell_content.split('\n')) == 1:
                draw.text(__content_coord, __cell_content,
                        font=load_font_cached(table_attribute_dict[__cell_coord]['font_path'], table_attribute_dict[__cell_coord]['font_size']),
                        fill=table_attribute_dict[__cell_coord]['fore_color'])
            else:
                # 有换行符的内容分两行输出
                for __content, __coord in zip(__cell_content.split('\n'), __content_coord):
                    draw.text(__coord, __content,
                        font=load_font_cached(table_attribute_dict[__cell_coord]['font_path'], table_attribute_dict[__cell_coord]['font_size']),
                        fill=table_attribute_dict[__cell_coord]['fore_color'])
            # 图标处理
            if table_attribute_dict[__cell_coord]['icon_config']:
                icon_img = __get_icon_image(table_attribute_dict[__cell_coord]['icon_config'], table_attribute_dict['icon_size'])
                image.paste(icon_img, content_icon_coord_list[__cell_idx]['icon'], icon_img)
            __cell_idx += 1



def __collect_font_texts(title_list:list, title_attribute_dict:dict, footnote_list:list, footnote_attribute_dict:dict, table_attribute_dict:dict) -> dict:
    """
    汇总每个字体文件需要渲染的全部文本：{字体文件路径: [文本, ...]}，用于渲染前的字体校验与缺字检查。
    """
    font_texts = {}
    for items, attribute_dict in ((title_list, title_attribute_dict), (footnote_list, footnote_attribute_dict)):
        for idx, item in enumerate(items):
            font_texts.setdefault(attribute_dict[idx]['font_path'], []).append(item['content'])
    for attribute in table_attribute_dict.values():
        # 单元格的属性是字典；表格整体属性（数值、合并信息等）不是
        if isinstance(attribute, dict) and 'font_path' in attribute:
            font_texts.setdefault(attribute['font_path'], []).append(attribute['content'])
    return font_texts


def __save_image(image, img_path):
    if image.mode == 'RGBA' and isinstance(img_path, (str, bytes, os.PathLike)):
        path = os.fspath(img_path)
        if os.path.splitext(os.fsdecode(path))[1].lower() in ('.jpg', '.jpeg'):
            background = Image.new('RGBA', image.size, (255, 255, 255, 255))
            image = Image.alpha_composite(background, image).convert('RGB')
    image.save(img_path)


def complex_table_pic(row_num:int, col_num:int, title_list:list, cell_dict:dict, font_path:str=None, img_path:str=None, footnote_list:list=[], col_width_dict:dict={},
        row_height_dict:dict={}, cell_merge_dict:dict={}, table_padding=30, table_line_width:int=3, table_line_color:str='#000000', pic_bk_color:str='#f1f2f6',
        *, layout_engine: str = 'basic'):
    """
    生成复杂的二维表格图像，与 generate_table_pic() 函数不同，此函数不再区分表头部分和数据部分，统一视为单元格。
    :param row_num: int，表格的行数
    :param col_num: int，表格的列数
    :param title_list: list, 标题内容及属性列表。示例:
        - `[{'content': 'I am the main title'}, {'content': 'I am the subtitle'}]`
        - `[{'content': 'I am the main title', 'font_size': 40, 'color': '#000000', 'align': 'center'}, {'content': 'I am the subtitle', 'align':'right'}]`
    :param cell_dict: dict, 表格单元格内容及属性字典。示例：
            `{'content': ['Header1','Header2','Data1','Data2']}`
        `content`键包含表格所有单元格的内容，并且都是字符串类型。还包括以下可选的键：
            `font_path`, `font_size`, `back_color`, `fore_color`, `align_h`, `align_v`, `icon_config`, `newline_margin_rate`, `padding_h`, `padding_v`。
        取值示例：
            - `{'content': ['Header1','Header2','Data1','Data2'], 'back_color': {'r0': '#FFFF00'}, 'fore_color': {'c1':'#00FF00'}, 'align_h': {6: 'left'}}`
    :param font_path: str, 可选参数，设置表格默认的字体文件路径。默认为 None，此时使用内置字体（Noto Sans SC，GBK 子集；覆盖中英文及常用符号），
        不再按操作系统查找系统字体。内置字体不包含的文字（如韩文、emoji）需要指定包含这些字符的字体文件，否则抛出 MissingGlyphError。
    :raises FontNotFoundError: 字体文件不存在或无法加载。
    :raises MissingGlyphError: 字体不包含某些待渲染的字符。
    :param img_path: str, 可选参数：设置保存图像的路径；如果设置为 None，则返回图像对象
    :param footnote_list: list, 可选参数，设置表格的脚注，取值方法同标题
    :param col_width_dict: dict, 可选参数，自定义列宽，示例：{0: 200} 表示第一列宽度为200像素。默认会根据文本内容自动计算合适的宽度。
    :param row_height_dict: dict, 可选参数，自定义行高，示例：{1: 80} 表示第二行高度为80像素。默认会根据文本内容自动计算合适的高度。
    :param cell_merge_dict: dict, 可选参数，设置合并单元格的信息。例如，{'0-0': [1,0], '0-5': [1, 2]} 表示坐标为 [0,0] 的单元格需向下合并1行；
        坐标为 [0,5] 的单元格向下合并1行，并向右合并2列；即共有6个单元格被合并。
    :param table_padding: int or dict, 可选参数，设置表格与图片的间距，默认为30
    :param table_line_width: int, 可选参数，设置表格线条的宽度，默认为3
    :param pic_bk_color: str, 可选参数，设置图片整个的背景色，默认为浅灰色：'#F1F2F6'
    :param table_line_color: str, 可选参数，设置表格线条的颜色，默认为黑色：'#000000'
    :param layout_engine: 仅限关键字，默认 'basic'。选择 'raqm' 需要当前 Pillow 支持 raqm。
    """
    with __render_layout_scope(layout_engine):
        return __complex_table_pic(row_num, col_num, title_list, cell_dict, font_path, img_path, footnote_list,
                                   col_width_dict, row_height_dict, cell_merge_dict, table_padding, table_line_width,
                                   table_line_color, pic_bk_color)


def __complex_table_pic(row_num, col_num, title_list, cell_dict, font_path, img_path, footnote_list,
                        col_width_dict, row_height_dict, cell_merge_dict, table_padding, table_line_width,
                        table_line_color, pic_bk_color):
    # 解析字体文件（None 表示内置字体）
    font_path = resolve_font_path(font_path)
    issues = WarningCollector()
    normalized = {}
    layout = validate_complex_table_pic(row_num, col_num, title_list, cell_dict, footnote_list,
                                        cell_merge_dict, collector=issues, normalized=normalized)
    col_width_dict = _validate_size_dict(col_width_dict, col_num, 'col_width_dict', issues)
    row_height_dict = _validate_size_dict(row_height_dict, row_num, 'row_height_dict', issues)
    title_list, cell_dict, footnote_list = normalized['title_list'], normalized['cell_dict'], normalized['footnote_list']
    # Default configuration value
    __default_config = __get_default_config()
    # 处理标题、脚注、表格/单元格的属性
    __title_attribute_dict = __process_title_attribute(font_path, title_list, __default_config)
    __footnote_attribute_dict = __process_footnote_attribute(font_path, footnote_list, __default_config)
    __table_attribute_dict = __process_table_attribute(font_path, row_num, col_num, cell_dict, layout, __default_config)
    # 校验用到的字体文件，并检查是否覆盖全部待渲染的字符（缺字时抛出 MissingGlyphError）
    check_font_coverage(__collect_font_texts(title_list, __title_attribute_dict, footnote_list, __footnote_attribute_dict, __table_attribute_dict))
    # 计算标题的大小
    __title_content_size, __title_rectangle_size = __get_title_footnote_size(title_list, __title_attribute_dict)
    # 计算脚注的大小
    __footnote_content_size, __footnote_rectangle_size = __get_title_footnote_size(footnote_list, __footnote_attribute_dict)
    # 计算表格单元格以及行、列的宽度和高度
    __cell_content_size_dict, __row_height_dict, __col_width_dict = __get_table_size(row_num, col_num, col_width_dict, row_height_dict, __table_attribute_dict, issues)
    if issues:
        warnings.warn(issues.message(), TablePicWarning, stacklevel=3)
    # 图标大小取最小行高减 20，至少为 1 像素。
    __table_attribute_dict['icon_size'] = max(1, min(__row_height_dict.values()) - 20)

    # 开始计算图片的总大小
    # 1. 宽度=max(标题宽度, 表格宽度, 脚注宽度)；其中表格宽度需要额外加上：表格线的宽度，表格左侧左右的padding宽度
    # 2. 高度=sum(标题高度, 表格高度, 脚注高度)
    __table_padding_t = table_padding.get('padding_t', __default_config['table_padding']) if isinstance(table_padding, dict) else table_padding
    __table_padding_b = table_padding.get('padding_b', __default_config['table_padding']) if isinstance(table_padding, dict) else table_padding
    __table_padding_h = table_padding.get('padding_h', __default_config['table_padding']) if isinstance(table_padding, dict) else table_padding

    # 计算表格整体的大小(不考虑表格的上、下、左、右间距，考虑线的宽度)
    __table_size = [sum(__col_width_dict.values())+(col_num+1)*table_line_width, sum(__row_height_dict.values())+(row_num+1)*table_line_width]

    # 图片宽度=max(标题宽度, 表格宽度, 脚注宽度)；其中表格宽度需要额外加上表格左右两侧与图片边缘的间距
    __pic_width = max([rec[0] for rec in __title_rectangle_size] + [rec[0] for rec in __footnote_rectangle_size] + [__table_size[0] + __table_padding_h*2])
    __pic_height = sum([rec[1] for rec in __title_rectangle_size] + [rec[1] for rec in __footnote_rectangle_size] + [__table_size[1] + __table_padding_t + __table_padding_b])

    # 创建图片对象
    image = Image.new('RGBA', (__pic_width, __pic_height), pic_bk_color)
    draw = ImageDraw.Draw(image)
    # 计算每个标题输出的坐标
    __title_coord_list, __y_pos = __get_title_footnote_coord(__pic_width, 0, __title_content_size, __title_rectangle_size, __title_attribute_dict)
    # 输出标题内容
    __draw_title_footnote(draw, __title_coord_list, title_list, __title_attribute_dict)
    # 计算表格的y轴开始位置（考虑标题的padding）
    __y_pos += __table_padding_t
    # ----------------------------------------------------------------------------------------
    # 表格的线和单元格的实现方式说明，以白色单元格和黑色边框的表格为例：
    # 1、计算表格的整体大小，绘制一个黑色背景的矩形
    # 2、然后再独立绘制白色背景的单元格矩形，就可实现绘制黑色边框的表格
    # 用此方法，可以省去计算每个边框线的坐标，也可以实现为不同的单元格填充不同的背景颜色
    # ----------------------------------------------------------------------------------------
    # 在整个图片的宽度下，计算整个表格输出位置坐标
    __table_x_pos = int((__pic_width - __table_size[0] - __table_padding_h*2)/2) + __table_padding_h
    if __table_size[0] > 0 and __table_size[1] > 0:
        draw.rectangle((__table_x_pos, __y_pos, __table_x_pos + __table_size[0] - 1, __y_pos + __table_size[1] - 1),
                       fill=table_line_color)
    # 单元格的开始坐标
    __x_pos = __table_x_pos + table_line_width
    __y_pos += table_line_width
    # 计算每个单元格矩形框的坐标，以及文本内容的坐标
    __cell_rectangle_coord_list, __cell_content_icon_coord_list = __get_table_cell_coord(__x_pos, __y_pos, row_num, col_num, __cell_content_size_dict, __row_height_dict, __col_width_dict , __table_attribute_dict, table_line_width)
    # 绘制单元格以及文本内容
    __draw_table(draw, image, row_num, col_num, __cell_rectangle_coord_list, __cell_content_icon_coord_list, __table_attribute_dict)

    # 开始绘制脚注
    __y_pos += __table_size[1] + __table_padding_b
    __footnote_coord_list, __y_pos = __get_title_footnote_coord(__pic_width, __y_pos, __footnote_content_size, __footnote_rectangle_size, __footnote_attribute_dict)
    __draw_title_footnote(draw, __footnote_coord_list, footnote_list, __footnote_attribute_dict)
    # 如果有图片路径则保存，否则返回图片对象
    if img_path:
        __save_image(image, img_path)
    else:
        return image
