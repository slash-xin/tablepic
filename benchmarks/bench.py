#!/usr/bin/env python3
'''
tablepic 渲染耗时基准。每个用例都在一个新的 Python 进程里运行，对应“脚本生成一张图就退出”的真实用法。

    python benchmarks/bench.py             # 使用已安装的 tablepic，未安装时回退到仓库的 src 目录
    python benchmarks/bench.py --repeat 5

“首次”是该进程内第一次生成这张表（字体、图标尚未加载），“之后”是同一进程内重复生成的最好成绩。
'''
import argparse
import json
import os
import platform
import subprocess
import sys
import time

WORK = [(15, 6, False), (15, 6, True), (50, 10, False), (50, 10, True), (200, 10, False), (200, 10, True)]
REGIONS = ['华东', '华南', '华北', '华中', '东北', '西南', '西北']
ICONS = ['arrow_up', 'arrow_down', 'circle_up', 'circle_down', 'square_up', 'square_down', 'triangle_up', 'triangle_down']
TITLES = [{'content': '各区域经营指标统计', 'padding_b': 0}, {'content': '统计日期：2026-12-03 单位：万元', 'font_size': 18, 'align': 'right', 'padding_t': 5}]


def make_table(rows, cols, icons):
    content = [[REGIONS[r % len(REGIONS)], f'项目{r}'] + [f'{(r * 37 + c * 13) % 100000:,.2f}' for c in range(cols - 2)] for r in range(rows)]
    cell_dict = {'content': content, 'back_color': {'r0': '#2e59a7'}, 'fore_color': {'r0': '#FFFFFF'}}
    if icons:
        cell_dict['icon_config'] = {f'{r}-{c}': f'{ICONS[(r + c) % 8]}@{("#2a6e3f", "#c12c1f")[(r + c) % 2]}' for r in range(1, rows) for c in range(2, cols)}
    return rows, cols, cell_dict


def timed(func):
    started = time.perf_counter()
    func()
    return time.perf_counter() - started


def run_single(rows, cols, icons, repeat):
    '''子进程：分别计时 import、首次生成、之后生成。'''
    started = time.perf_counter()
    try:
        import tablepic
    except ImportError:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))
        import tablepic
    import_s = time.perf_counter() - started
    _, _, cell_dict = make_table(rows, cols, icons)

    def render():
        return tablepic.complex_table_pic(rows, cols, TITLES, cell_dict)

    started = time.perf_counter()
    image = render()
    first_s = time.perf_counter() - started
    later_s = min(timed(render) for _ in range(repeat - 1))
    print(json.dumps({'import_ms': import_s * 1000, 'first_ms': first_s * 1000, 'later_ms': later_s * 1000, 'size': image.size}))


def main():
    parser = argparse.ArgumentParser(description='tablepic 渲染耗时基准')
    parser.add_argument('--repeat', type=int, default=3, help='每个用例生成的次数（含首次），默认 3')
    parser.add_argument('--single', nargs=3, type=int, metavar=('ROWS', 'COLS', 'ICONS'), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.single:
        run_single(args.single[0], args.single[1], bool(args.single[2]), args.repeat)
        return

    import PIL
    print(f'Python {platform.python_version()} / Pillow {PIL.__version__} / {platform.machine()}   每个用例一个新进程，单位 ms')
    print(f"{'表格':<10}{'图标':<6}{'import':>9}{'首次':>10}{'之后':>10}   图片尺寸")
    for rows, cols, icons in WORK:
        out = subprocess.check_output([sys.executable, os.path.abspath(__file__), '--single', str(rows), str(cols), str(int(icons)), '--repeat', str(args.repeat)], text=True)
        r = json.loads(out.strip().splitlines()[-1])
        print(f"{rows}x{cols:<7}{'有' if icons else '无':<6}{r['import_ms']:>9.0f}{r['first_ms']:>10.0f}{r['later_ms']:>10.0f}   {r['size'][0]}x{r['size'][1]}")


if __name__ == '__main__':
    main()
