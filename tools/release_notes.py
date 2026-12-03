#!/usr/bin/env python3
'''
从 README.md 里 “### vX.Y.Z” 的版本说明段落生成 GitHub Release 的说明文字。

    python tools/release_notes.py v0.3.0 > release-notes.md

README 中没有对应段落时，说明文字只包含标题、PyPI 链接和与上一个标签的完整变更对比链接。
'''
import re
import subprocess
import sys


def main(tag: str) -> None:
    version = tag.lstrip('v')
    text = open('README.md', encoding='utf-8').read()
    match = re.search(rf'^### {re.escape(tag)}[ \t]*$', text, flags=re.M)
    if match:
        rest = text[match.end():]
        next_heading = re.search(r'^#{2,3} ', rest, flags=re.M)
        body = rest[:next_heading.start()] if next_heading else rest
    else:
        body = ''

    try:
        previous = subprocess.check_output(['git', 'describe', '--tags', '--abbrev=0', f'{tag}^'], stderr=subprocess.DEVNULL).decode().strip()
    except (OSError, subprocess.CalledProcessError):
        previous = ''

    footer = [f'**PyPI**：https://pypi.org/project/tablepic/{version}/']
    if previous:
        footer.append(f'**完整变更**：https://github.com/slash-xin/tablepic/compare/{previous}...{tag}')
    sys.stdout.write((body.strip() or tag) + '\n\n' + '\n'.join(footer) + '\n')


if __name__ == '__main__':
    main(sys.argv[1])
