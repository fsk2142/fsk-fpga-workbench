#!/usr/bin/env python3
"""只读检查已确认自有 FSK RTL 的 R01/R02/R61/V16a/V16b；不解析 HDL。"""

import argparse
import fnmatch
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata

_TOTAL_RULES = 137
SUPPORTED = ['R01', 'R02', 'R61', 'V16a', 'V16b']
NOT_CHECKED = f'V15 显示行宽、其他 {_TOTAL_RULES - len(SUPPORTED)} 条规则、HDL 语法、端口绑定、功能、CDC、综合及时序均未由本脚本检查。'
EXCLUDED_PARTS = {'vendor', 'third_party', 'third-party', 'generated', 'ip',
                  'tb', 'testbench', 'testbenches', 'tests', 'backup', 'backups',
                  '.git'}
AUTHOR = re.compile(r'^[ \t]*(?://|\*|/\*)[ \t]*Author[ \t]*:[ \t]*(.*?)[ \t]*(?://|\*/)?[ \t]*$', re.M)
NEWLINE = re.compile(r'\r\n|\r|\n')
TAIL = re.compile(r'(?:\r\n|[\r\n])(?:[ \t]*(?:\r\n|[\r\n]))*\Z')
PROTECTED = re.compile(
    r'(?P<directive>^[ \t]*`(?:define|undef|include|ifdef|ifndef|elsif|else|endif|resetall|timescale|default_nettype|pragma|line|begin_keywords|end_keywords)\b(?:[^\r\n]*\\\r?\n)*[^\r\n]*)'
    r'|(?P<comment>//[^\r\n]*|/\*[\s\S]*?(?:\*/|\Z))'
    r'|(?P<string>"(?:\\[\s\S]|[^"\\\r\n])*(?:"|(?=\r?$)))'
    r'|(?P<escaped>\\[^\s]+)', re.M)
TOOL_COMMENT = re.compile(r'//[ \t]*(?:synthesis|synopsys|verilator|pragma|cadence|altera|xilinx|vivado|lint|translate_(?:on|off))\b', re.I)


def display_width(text):
    width = 0
    for char in text:
        width += 4 - width % 4 if char == '\t' else 2 if unicodedata.east_asian_width(char) in 'WF' else 1
    return width


def point(text, offset):
    endings = list(NEWLINE.finditer(text, 0, offset))
    start = endings[-1].end() if endings else 0
    return len(endings) + 1, offset - start + 1


def top_authors(text):
    """只读取首个代码/指令前的注释；未闭合块不猜作者边界。"""
    cursor = 0
    while cursor < len(text):
        if text[cursor].isspace():
            cursor += 1
        elif text.startswith('//', cursor):
            ending = NEWLINE.search(text, cursor + 2)
            cursor = ending.end() if ending else len(text)
        elif text.startswith('/*', cursor):
            end = text.find('*/', cursor + 2)
            if end == -1:
                return None
            cursor = end + 2
        else:
            break
    header = text[:cursor].replace('\r\n', '\n').replace('\r', '\n')
    return AUTHOR.findall(header)


def check_file(path, excludes=()):
    path = Path(path)
    result = {'path': str(path), 'status': 'unresolved', 'checked_rules': [],
              'not_checked': NOT_CHECKED, 'findings': []}
    try:
        resolved = path.resolve()
        result['path'] = str(resolved)
        normalized = resolved.as_posix()
        if any(part.casefold() in EXCLUDED_PARTS for part in resolved.parts):
            result.update(status='skipped', reason='已知外部、生成、板级、测试或历史目录。')
            return result
        if any(fnmatch.fnmatchcase(normalized.casefold(), pattern.replace('\\', '/').casefold())
               or fnmatch.fnmatchcase(path.name.casefold(), pattern.casefold()) for pattern in excludes):
            result.update(status='skipped', reason='调用方明确排除的文件。')
            return result
        if not resolved.is_file():
            result['reason'] = '输入必须是存在、可读取的具体文件；不递归扫描目录。'
            return result
        if resolved.suffix.lower() not in {'.v', '.sv', '.vh', '.svh'}:
            result.update(status='skipped', reason='不支持的文件类型。')
            return result
        raw = resolved.read_bytes()
    except OSError as error:
        result['reason'] = '读取失败：' + str(error)
        return result
    result['sha256'] = hashlib.sha256(raw).hexdigest()
    bom = 3 if raw.startswith(b'\xef\xbb\xbf') else 0
    error_offset = None
    try:
        text = raw[bom:].decode('utf-8')
    except UnicodeDecodeError as error:
        error_offset = bom + error.start
        text = raw[bom:].decode('utf-8', errors='replace')
    authors = top_authors(text)
    if authors is None or any('\ufffd' in value for value in authors):
        result['reason'] = '顶部注释或作者字段无法可靠识别。'
        return result
    if authors != ['FSK']:
        if not authors and error_offset is not None:
            result['reason'] = '编码无效且无法确认作者门槛。'
        else:
            result.update(status='skipped', reason='顶部唯一 Author 字段不完整等于 FSK。')
        return result

    def add(rule, reason, offset=0, byte_offset=None, status='warning'):
        line, column = point(text, offset)
        start = offset - column + 1
        finding = {'rule_id': rule, 'status': status, 'warning_level': 'serious' if status == 'warning' else None,
                   'line': line, 'column': column, 'display_column': display_width(text[start:offset]) + 1, 'reason': reason}
        if byte_offset is not None:
            finding['byte_offset'] = byte_offset
        result['findings'].append(finding)

    result['checked_rules'] = ['R01', 'R61']
    if bom:
        add('R61', 'UTF-8 文件不能带 BOM。', byte_offset=0)
    if error_offset is not None:
        prefix = raw[bom:error_offset].decode('utf-8', errors='replace')
        add('R01', '不是有效 UTF-8；其他文本检查未运行。', len(prefix), error_offset)
        result.update(status='fail', not_run_rules=['R02', 'V16a', 'V16b'])
        return result
    result['checked_rules'] = SUPPORTED.copy()
    non_lf = re.search(r'\r\n|\r', text)
    if non_lf:
        add('R02', '全文应使用 LF，定位首处非 LF 换行。', non_lf.start())
    if text:
        tail = TAIL.search(text)
        if tail is None:
            add('R02', '文件末尾须保留一个换行。', len(text))
        else:
            endings = list(NEWLINE.finditer(tail[0]))
            if len(endings) > 1:
                add('R02', '文件末尾有多余空行，只保留一个 LF。', tail.start() + endings[0].end())
    regions = list(PROTECTED.finditer(text))

    def protected(offset):
        for region in regions:
            if region.lastgroup == 'escaped' and region.end() == offset and offset < len(text) and text[offset].isspace():
                return True
            if region.start() <= offset < region.end():
                if ((region.lastgroup == 'string' and (len(region[0]) < 2 or not region[0].endswith('"')))
                        or (region[0].startswith('/*') and not region[0].endswith('*/'))):
                    return 'unresolved'
                if region.lastgroup != 'comment' or region[0].startswith('/*') or TOOL_COMMENT.match(region[0]):
                    return True
        return False

    offset = 0
    for line in NEWLINE.split(text):
        trailing = re.search(r'[ \t]+$', line)
        for tab in re.finditer(r'\t', line):
            if trailing and tab.start() >= trailing.start():
                continue
            protection = protected(offset + tab.start())
            if protection == 'unresolved':
                add('V16a', 'Tab 所在词法区域未闭合，需人工确认。', offset + tab.start(), status='unresolved')
            elif not protection:
                add('V16a', '普通排版使用空格，不能使用 Tab。', offset + tab.start())
        if trailing:
            pos = offset + trailing.start()
            if protected(pos) or line[:trailing.start()].endswith('\\'):
                add('V16b', '尾随空白处于词法保护或物理续行边界，需人工确认。', pos, status='unresolved')
            else:
                add('V16b', '行尾有多余空白。', pos)
        ending = NEWLINE.match(text, offset + len(line))
        offset += len(line) + (len(ending[0]) if ending else 0)
    result['status'] = ('fail' if any(x['status'] == 'warning' for x in result['findings']) else
                        'unresolved' if result['findings'] else 'pass_checked_rules')
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('files', nargs='+', help='调用方已确认来源的具体自有 RTL 文件')
    parser.add_argument('--exclude', action='append', default=[], help='排除路径或文件名 glob，可重复')
    parser.add_argument('--json', action='store_true', help='输出 UTF-8 JSON')
    args = parser.parse_args(argv)
    unique = {}
    for filename in args.files:
        unique.setdefault(str(Path(filename).absolute()).casefold(), filename)
    results = [check_file(path, args.exclude) for path in unique.values()]
    counts = {status: sum(item['status'] == status for item in results)
              for status in ['pass_checked_rules', 'fail', 'skipped', 'unresolved']}
    if counts['fail']:
        status, code = 'fail', 1
    elif counts['unresolved']:
        status, code = 'unresolved', 2
    elif not counts['pass_checked_rules']:
        status, code = 'not_checked', 2
    else:
        status, code = 'pass_checked_rules', 0
    report = {'status': status, 'coverage': {'kind': 'file_hygiene_only',
              'supported_rules': SUPPORTED, 'not_checked': NOT_CHECKED},
              'counts': counts, 'files': results}
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(status.upper() + ' [R01/R02/R61/V16a/V16b only]')
        for item in results:
            print(item['status'] + ': ' + item['path'])
            for hit in item['findings']:
                print('  ' + hit['rule_id'] + ' L' + str(hit['line']) + ':' + str(hit['column']) + ' ' + hit['reason'])
            if item.get('reason'):
                print('  ' + item['reason'])
        print(NOT_CHECKED)
    return code


if __name__ == '__main__':
    raise SystemExit(main())
