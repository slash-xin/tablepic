#!/usr/bin/env python3
'''
构建 tablepic 的内置字体。仅维护者使用，tablepic 运行时不依赖 fontTools。

把官方 Noto Sans SC Regular 子集化为「GBK 全部字符 ∪ 常用符号区段」，输出到 src/tablepic/fonts/：
    NotoSansSC-GBK.otf   内置字体
    OFL.txt              字体许可
    manifest.json        来源、版本、校验和、字符集规则

用法：
    python -m pip install fonttools pillow
    python tools/build_font.py                                            # 下载官方字体（校验 sha256）并构建
    python tools/build_font.py --source NotoSansSC-Regular.otf --license LICENSE
'''
import argparse
import datetime
import hashlib
import json
import os
import platform
import sys
import tempfile
import urllib.request

import fontTools
import PIL
from fontTools import subset
from fontTools.ttLib import TTFont
from PIL import ImageFont

# 上游发布 tag。官方文件被更新时 sha256 会失配，需要人工确认上游变更（版本、许可）后再更新这里。
NOTO_CJK_TAG = 'Sans2.004'
SOURCE_URL = f'https://raw.githubusercontent.com/notofonts/noto-cjk/{NOTO_CJK_TAG}/Sans/SubsetOTF/SC/NotoSansSC-Regular.otf'
LICENSE_URL = f'https://raw.githubusercontent.com/notofonts/noto-cjk/{NOTO_CJK_TAG}/LICENSE'
SOURCE_SHA256 = 'faa6c9df652116dde789d351359f3d7e5d2285a2b2a1f04a2d7244df706d5ea9'

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONT_DIR = os.path.join(ROOT, 'src', 'tablepic', 'fonts')
OUTPUT_NAME = 'NotoSansSC-GBK.otf'
LICENSE_NAME = 'OFL.txt'
MANIFEST_NAME = 'manifest.json'

# 子集是修改版（Modified Version）。Noto Sans SC 未声明保留字体名，这里仍明确标注为子集，避免与官方完整字体混淆。
SUBSET_FULL_NAME = 'Noto Sans SC GBK Subset'
SUBSET_PS_NAME = 'NotoSansSC-GBKSubset'

# 常用符号区段，与 GBK 字符集取并集。
COMMON_RANGES = [
    (0x0020, 0x007E),  # 基本拉丁字母、数字、标点
    (0x00A0, 0x00FF),  # 拉丁补充：é ü ñ ¥ © ° ± µ
    (0x0100, 0x017F),  # 拉丁扩展-A：含拼音声调字母 ā á ǎ à
    (0x2000, 0x206F),  # 常用标点：– — ‘’ “” … ‰ ′ ″ •
    (0x20A0, 0x20CF),  # 货币符号：€ ₩
    (0x2100, 0x214F),  # 字母式符号：℃ № ™
    (0x2190, 0x21FF),  # 箭头
    (0x2200, 0x22FF),  # 数学运算符：± × ÷ ≈ ≤ ≥ ∞ √ ∑
    (0x2460, 0x24FF),  # 带圈数字：① ②
    (0x2500, 0x257F),  # 制表符
    (0x25A0, 0x25FF),  # 几何图形：■ ● ▲
    (0x3000, 0x303F),  # CJK 标点符号：、。〈〉《》「」
    (0x3300, 0x33FF),  # CJK 兼容字符：㎡ ㎞ ㎏
    (0xFF00, 0xFFEF),  # 全角字符
]
SANITY_TEXTS = ['表格 Table 1,234.56%', '繁體中文 堃喆昇 東京タワー', 'αβγ ±℃ √∑ ①㎡ → ↑']

CHARSET_RULE = 'GBK（CP936）全部两字节字符 ∪ 常用符号区段'


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def download(url: str, dest: str) -> None:
    print(f'下载 {url}')
    with urllib.request.urlopen(url, timeout=120) as response, open(dest, 'wb') as f:
        f.write(response.read())


def gbk_charset() -> set:
    '''GBK 两字节编码能解码出的全部字符：简体、繁体、日文假名、希腊与西里尔字母、制表符等。'''
    chars = set()
    for hi in range(0x81, 0xFF):
        for lo in list(range(0x40, 0x7F)) + list(range(0x80, 0xFF)):
            try:
                chars.add(bytes((hi, lo)).decode('gbk'))
            except UnicodeDecodeError:
                pass
    return chars


def build_charset() -> set:
    chars = gbk_charset()
    for start, end in COMMON_RANGES:
        chars.update(chr(code) for code in range(start, end + 1))
    return chars


def mark_as_subset(font: TTFont) -> None:
    for record in font['name'].names:
        if record.nameID == 3:    # 唯一字体标识
            record.string = f'{record.toUnicode()};GBK-subset'
        elif record.nameID == 4:  # 完整字体名
            record.string = SUBSET_FULL_NAME
        elif record.nameID == 6:  # PostScript 名
            record.string = SUBSET_PS_NAME


def subset_font(source: str, output: str, charset: set) -> None:
    options = subset.Options()
    # 只保留必要的名称记录（必须传 int，CLI 才会自动转换）；13、14 为许可描述与链接，OFL 要求许可随字体一起分发
    options.name_IDs = [0, 1, 2, 3, 4, 5, 6, 13, 14]
    font = subset.load_font(source, options)
    subsetter = subset.Subsetter(options=options)
    subsetter.populate(text=''.join(sorted(charset)))
    subsetter.subset(font)
    mark_as_subset(font)
    subset.save_font(font, output, options)
    font.close()


def verify(source: str, output: str, charset: set) -> dict:
    '''确认子集没有丢失原字体中存在的目标字符，并且 Pillow 可以正常加载、渲染。'''
    source_cmap = TTFont(source, lazy=True).getBestCmap()
    font = TTFont(output, lazy=True)
    cmap = font.getBestCmap()
    lost = sorted(c for c in charset if ord(c) in source_cmap and ord(c) not in cmap)
    if lost:
        sys.exit(f'子集丢失了原字体中存在的 {len(lost)} 个字符，例如：{"".join(lost[:20])}')
    for text in SANITY_TEXTS:
        if any(ord(c) not in cmap for c in text if not c.isspace()):
            sys.exit(f'自检失败，子集缺少示例文本的字符：{text}')
    ImageFont.truetype(output, 20).getbbox('表格')
    info = {'glyphs': font['maxp'].numGlyphs, 'codepoints': len(cmap),
            'family': font['name'].getDebugName(1), 'full_name': font['name'].getDebugName(4),
            'license': font['name'].getDebugName(13)}
    if info['family'] != 'Noto Sans SC' or info['full_name'] != SUBSET_FULL_NAME or not info['license']:
        sys.exit(f'子集的名称表不完整：{info}')
    return info


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description='构建 tablepic 的内置字体')
    parser.add_argument('--source', help='本地字体文件（默认从上游 tag 下载）')
    parser.add_argument('--license', help='本地许可文件（默认从上游 tag 下载）')
    parser.add_argument('--allow-unpinned', action='store_true', help='允许使用校验和与已固定值不同的字体文件')
    parser.add_argument('--output-dir', default=FONT_DIR, help='输出目录（默认：src/tablepic/fonts）')
    args = parser.parse_args(argv)

    os.makedirs(args.output_dir, exist_ok=True)
    output = os.path.join(args.output_dir, OUTPUT_NAME)
    charset = build_charset()
    with tempfile.TemporaryDirectory(prefix='tablepic-font-') as work:
        source = args.source or os.path.join(work, 'NotoSansSC-Regular.otf')
        license_file = args.license or os.path.join(work, 'LICENSE')
        if not args.source:
            download(SOURCE_URL, source)
        if not args.license:
            try:
                download(LICENSE_URL, license_file)
            except OSError as e:
                sys.exit(f'许可文件下载失败（{e}），请通过 --license 指定本地文件。')

        source_sha256 = sha256_file(source)
        if source_sha256 != SOURCE_SHA256 and not args.allow_unpinned:
            sys.exit(f'字体文件的 sha256 与已固定的值不一致：\n  {source_sha256}\n  {SOURCE_SHA256}\n'
                     '请确认上游变更后更新 SOURCE_SHA256，或加 --allow-unpinned 继续。')
        source_names = TTFont(source, lazy=True)['name']
        source_info = {
            'sha256': source_sha256, 'size_bytes': os.path.getsize(source),
            'copyright': source_names.getDebugName(0), 'version': source_names.getDebugName(5),
        }
        with open(license_file, 'rb') as f:
            license_text = f.read().decode('utf-8')

        subset_font(source, output, charset)
        info = verify(source, output, charset)

    # OFL 要求版权声明与许可一起分发：第一行取字体自带的版权信息，其后为上游发布的许可全文
    with open(os.path.join(args.output_dir, LICENSE_NAME), 'w', encoding='utf-8', newline='\n') as f:
        f.write(f'{source_info["copyright"]}\n\n{license_text}')

    manifest = {
        'font': 'Noto Sans SC Regular（与思源黑体 Source Han Sans 同源）',
        'license': 'SIL Open Font License 1.1，全文见同目录 OFL.txt',
        'source': {
            'url': SOURCE_URL, 'file': 'NotoSansSC-Regular.otf', **source_info,
        },
        'subset': {
            'file': OUTPUT_NAME, 'sha256': sha256_file(output), 'size_bytes': os.path.getsize(output),
            'glyphs': info['glyphs'], 'codepoints': info['codepoints'], 'family': info['family'], 'full_name': info['full_name'],
        },
        'charset': {'rule': CHARSET_RULE, 'common_ranges': [f'U+{s:04X}..U+{e:04X}' for s, e in COMMON_RANGES],
                    'codepoints': len(charset)},
        'generated_at': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        'tools': {'python': platform.python_version(), 'fonttools': fontTools.version, 'pillow': PIL.__version__},
    }
    with open(os.path.join(args.output_dir, MANIFEST_NAME), 'w', encoding='utf-8', newline='\n') as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
        f.write('\n')

    print(f'已生成 {output}')
    print(f'  来源：Noto Sans SC Regular {source_info["version"].split(";")[0]}，'
          f'{source_info["size_bytes"] / 1e6:.2f} MB，校验和 {source_sha256[:12]}…')
    print(f'  子集：{manifest["subset"]["size_bytes"] / 1e6:.2f} MB，{info["glyphs"]} 个字形，{info["codepoints"]} 个码点；字符集 {len(charset)} 个码点')
    print(f'  校验和：{manifest["subset"]["sha256"]}')


if __name__ == '__main__':
    main()
