'''新旧 API 的像素回归基线。设置 TABLEPIC_UPDATE_GOLDEN=1 可重新生成整套基线。'''
import json
import os
import platform
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import PIL
import pytest
from PIL import Image

import tablepic as tp
from tablepic.font import bundled_font_path


def __complex_basic():
    return tp.complex_table_pic(
        2, 1, [{'content': '月报'}], {'content': ['华东 120', '']},
        footnote_list=[{'content': '单位：件'}],
    )


def __complex_icons():
    cells = {
        'content': [['上升', '增长', '下降', '下行'], ['满意', '持平', '稳定', '62.5%']],
        'icon_config': {
            '0-0': 'arrow_up@#237445', '0-1': 'circle_up@#237445',
            '0-2': 'square_down@#bb3322', '0-3': 'triangle_down@#bb3322',
            '1-0': 'happy_face@#237445', '1-1': 'cicle_neutral@#916600',
            '1-2': 'neutral@#916600', '1-3': 'percent_62.5@#3267ad',
        },
        'back_color': {'1-3': '#dce9f8'},
    }
    return tp.complex_table_pic(2, 4, [], cells)


def __complex_merges():
    # 左上角占两行两列，可见格序号 1 对应第一行第三列。
    merges = {'0-0': [1, 1], 1: [0, 1], '2,0': [0, 1], '-1,-2': [0, 1]}
    cells = {'content': ['汇总', '指标', '甲', '乙', '上期', '10', '20', '本期', '30', '40']}
    return tp.complex_table_pic(4, 4, [], cells, cell_merge_dict=merges)


def __complex_multiline():
    return tp.complex_table_pic(
        3, 1, [], {'content': ['第一行\n\n第三行', '\n首行留空', '末行留空\n']},
    )


def __complex_styles():
    cells = {
        'content': [['区域名称', '数量'], ['华东', '120']],
        'font_path': {'1-0': bundled_font_path()},
        'font_size': {'0-0': 24, '1-1': 16},
        'back_color': {'0-0': '#37556d', '1-1': '#dcead9'},
        'fore_color': {'0-0': '#ffffff', '1-1': '#245726'},
        'align_h': {'1-0': 'left', '1-1': 'right'},
    }
    return tp.complex_table_pic(2, 2, [], cells)


def __legacy_basic():
    titles = [{'content': '各区域月度指标汇总表'}, {'content': '十二月', 'align': 'left'},
              {'content': '单位：件', 'align': 'right'}]
    return tp.generate_table_pic(
        2, 2, titles, {'content': ['区域', '数量'], 'font_size': 20},
        {'content': [['华东', '120']]}, footnote_list=[{'content': '来源：月报'}],
    )


def __legacy_merged_header():
    # 沿用 README 的两行八列表头和单行文字版本，仅保留一行数据。
    headers = ['Merge row and column', 'MergedHead2', 'row merged'] + [
        f'Header{i + 1}' for i in range(5)
    ]
    return tp.generate_table_pic(
        3, 8, [], {'content': headers, 'font_size': 16},
        {'content': [[f'Data{i}' for i in range(8)]]}, cell_width=120,
        cell_merge_dict={'0-0': [1, 2], '0-3': [0, 2], '0-6': [1, 0]},
    )


def __legacy_data_styles():
    data = {
        'content': [['A1', 'B1'], ['A2', 'B2']],
        'bk_color': {'r0': '#d0e5f7', 'c1': '#d2efd8', '0-1': '#f6dfb8'},
    }
    return tp.generate_table_pic(3, 2, [], {'content': ['A', 'B'], 'font_size': 20}, data)


def __legacy_multiline():
    return tp.generate_table_pic(
        2, 2, [], {'content': ['区域', '数量'], 'font_size': 20},
        {'content': [['华东 East 12\n合计', '120']]}, cell_width=80,
    )


def __legacy_multiline_header():
    return tp.generate_table_pic(
        2, 1, [], {'content': ['row\nmerged']}, {'content': [['A']]},
    )


CASES = {
    'complex_basic': __complex_basic,
    'complex_icons': __complex_icons,
    'complex_merges': __complex_merges,
    'complex_multiline': __complex_multiline,
    'complex_styles': __complex_styles,
    'legacy_basic': __legacy_basic,
    'legacy_merged_header': __legacy_merged_header,
    'legacy_data_styles': __legacy_data_styles,
    'legacy_multiline': __legacy_multiline,
    'legacy_multiline_header': __legacy_multiline_header,
}


def __update_golden(directory, environment):
    directory.mkdir(exist_ok=True)
    # 所有用例都渲染成功后再替换，避免中途失败留下混合基线。
    with TemporaryDirectory(dir=directory) as temp:
        staged = Path(temp)
        for name, render in CASES.items():
            render().save(staged / f'{name}.png', optimize=True)
        manifest = staged / 'manifest.json'
        manifest.write_text(json.dumps(environment, indent=2) + '\n', encoding='utf-8')
        for path in staged.glob('*.png'):
            path.replace(directory / path.name)
        manifest.replace(directory / manifest.name)


@pytest.fixture(scope='module')
def golden_dir():
    directory = Path(__file__).with_name('golden')
    manifest = directory / 'manifest.json'
    environment = {
        'python': f'{sys.version_info.major}.{sys.version_info.minor}',
        'pillow': PIL.__version__,
        'layout': 'basic',  # 所有基准图均使用两个渲染接口的默认排版引擎
        'system': platform.system(),
        'machine': platform.machine(),
    }
    if os.environ.get('TABLEPIC_UPDATE_GOLDEN') == '1':
        __update_golden(directory, environment)
    elif not manifest.exists():
        pytest.skip('未找到 golden 基线（tests/golden/manifest.json）')
    baseline = json.loads(manifest.read_text(encoding='utf-8'))
    if environment != baseline:
        differences = [
            f'{key}（基线 {baseline.get(key)!r}，当前 {environment.get(key)!r}）'
            for key in sorted(environment.keys() | baseline.keys())
            if key not in baseline or key not in environment or environment[key] != baseline[key]
        ]
        pytest.skip('golden 环境不同：' + '、'.join(differences))
    return directory


@pytest.mark.parametrize('name', CASES)
def test_golden(name, golden_dir):
    actual = CASES[name]()
    with Image.open(golden_dir / f'{name}.png') as expected:
        assert actual.size == expected.size
        assert actual.mode == expected.mode
        assert actual.tobytes() == expected.tobytes()
