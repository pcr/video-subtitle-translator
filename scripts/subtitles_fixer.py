#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
subtitles_fixer.py - 专有名词修订工具

用法:
  # 仅检索
  python3 subtitles_fixer.py input.srt --search -o glossary.txt

  # 基于对照表修订
  python3 subtitles_fixer.py input.srt --fix -g glossary.txt
"""

import argparse
import re
import sys
from collections import defaultdict
from pathlib import Path


# 常见专有名词推荐翻译词典
RECOMMENDED_TRANSLATIONS = {
    'Trevor': '特雷弗',
    'Trevor Slattery': '特雷弗·斯拉特利',
    'Simon': '西蒙',
    'Simon Williams': '西蒙·威廉姆斯',
    'Linda': '琳达',
    'Cleary': '克利里',
    'Janelle': '贾内尔',
    'Ruth Bakshi': '露丝·巴克希',
    'Ron Jenkins': '罗恩·詹金斯',
    'David Garrick': '大卫·加里克',
    'Glenda Jackson': '格伦达·杰克逊',
    'Sarah Paulson': '莎拉·保罗森',
    'Joe Pantoliano': '乔·潘托利亚诺',
    'Vanya': '万尼亚',
    'Vivian': '维维安',
    'Carlyle': '卡莱尔',
    'Igby': '伊比',
    'Joey Pants': '乔伊·潘茨',
    'Damage Control': '损害控制部',
    'Department of Damage Control': '损害控制部',
    'South Shore Hospital': '南岸医院',
    'Hollywood': '好莱坞',
    'London Zoo': '伦敦动物园',
    'Wonder Man': '奇迹人',
    'Igby Goes Down': '懒虫伊比',
    'Coronation Street': '皇冠街',
    'Kuwait': '科威特',
    'Ali Al Salem': '阿里·萨勒姆',
    'Mandarin': '曼达林',
    'Von Kovak': '冯·科瓦克',
}


def parse_srt_blocks(path):
    """解析 SRT 文件的所有块"""
    with open(path, 'r', encoding='utf-8') as f:
        content = f.read()
    
    blocks = content.strip().split('\n\n')
    subtitles = []
    
    for block in blocks:
        lines = block.split('\n')
        if len(lines) < 3:
            continue
        
        try:
            idx = int(lines[0].strip())
            timestamps = lines[1].strip()
            start, end = timestamps.split(' --> ')
            # 收集时间戳之后的所有行（原文+译文混合）
            content_lines = [l.strip() for l in lines[2:] if l.strip()]
            subtitles.append({
                'idx': idx,
                'start': start,
                'end': end,
                'content': content_lines
            })
        except (ValueError, IndexError):
            continue
    
    return subtitles


def find_untranslated_terms(srt_path):
    """查找所有需要翻译的英文专有名词"""
    subtitles = parse_srt_blocks(srt_path)
    
    # 匹配 [Name] 格式
    bracket_name = re.compile(r'\[([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)\]')
    # 匹配纯英文词组
    english_word = re.compile(r'\b([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,}){0,3})\b')
    
    exclude_words = {
        'The', 'This', 'That', 'These', 'Those', 'What', 'When', 'Where',
        'Why', 'How', 'There', 'Here', 'Then', 'Once', 'Okay', 'Yeah',
        'Mm', 'Hmm', 'Ah', 'Oh', 'Hey', 'Look', 'Well', 'Back', 'Still',
        'Good', 'Right', 'Last', 'First', 'Next', 'Other', 'Such', 'More',
        'Some', 'Each', 'Both', 'All', 'Any', 'Most', 'Much', 'Many',
        'Just', 'Like', 'Know', 'Think', 'Want', 'Need', 'Would', 'Could',
        'Should', 'Will', 'Can', 'May', 'Might', 'Must', 'Have', 'Has',
        'Going', 'Coming', 'Getting', 'Making', 'Taking', 'Doing',
        'Actually', 'Probably', 'Definitely', 'Seriously', 'Basically',
        'Because', 'Before', 'After', 'About', 'Between', 'Through',
        'During', 'Under', 'Above', 'Below', 'Again', 'Further',
    }
    
    names_to_translate = set(RECOMMENDED_TRANSLATIONS.keys())
    
    untranslated = defaultdict(lambda: {'count': 0, 'examples': []})
    
    for sub in subtitles:
        for line in sub['content']:
            # 查找 [Name] 格式
            bracket_matches = bracket_name.findall(line)
            for name in bracket_matches:
                if name in names_to_translate and name not in exclude_words:
                    untranslated[name]['count'] += 1
                    if len(untranslated[name]['examples']) < 3:
                        untranslated[name]['examples'].append(f"[{name}] (行{sub['idx']})")
            
            # 查找普通英文词
            word_matches = english_word.findall(line)
            for word in word_matches:
                if word in names_to_translate and word not in exclude_words:
                    untranslated[word]['count'] += 1
                    if len(untranslated[word]['examples']) < 3:
                        untranslated[word]['examples'].append(f"{word} (行{sub['idx']})")
    
    return untranslated


def apply_fixes(srt_path, fixes, output_path=None):
    """应用修订 - 只修改译文部分（包含中文的行）"""
    with open(srt_path, 'r', encoding='utf-8') as f:
        content = f.read()
    
    lines = content.split('\n')
    
    for i, line in enumerate(lines):
        # 只处理包含中文的行（译文行）
        if not re.search('[\u4e00-\u9fff]', line):
            continue
        
        for term, replacement in fixes.items():
            if replacement == term:
                continue
            
            # 替换 [Term] 格式
            pattern1 = re.compile(r'\[' + re.escape(term) + r'\]')
            if pattern1.search(line):
                lines[i] = pattern1.sub('[' + replacement + ']', lines[i])
            
            # 替换普通词
            pattern2 = re.compile(r'\b' + re.escape(term) + r'\b', re.IGNORECASE)
            if pattern2.search(line):
                lines[i] = pattern2.sub(replacement, lines[i])
    
    output = output_path or srt_path
    with open(output, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines))
    
    # 统计修订数量
    fixed_items = set(fixes.keys()) - {k for k, v in fixes.items() if v == k}
    
    print(f"\n完成！")
    print(f"已修订: {', '.join(sorted(fixed_items))}")
    print(f"输出文件: {output}")


def search_only(srt_path, output_file):
    """仅检索"""
    print("=" * 60)
    print("专有名词修订工具 - 检索模式")
    print("=" * 60)
    
    print("\n正在检索需要翻译的专有名词...")
    untranslated = find_untranslated_terms(srt_path)
    
    if not untranslated:
        print("\n未发现需要翻译的专有名词！")
        return
    
    with open(output_file, 'w', encoding='utf-8') as f:
        f.write("# 专有名词对照表\n")
        f.write("# 格式: 英文 => 推荐翻译\n")
        f.write("# = 保留原文\n")
        f.write("# 删除行表示不修改\n\n")
        
        for term in sorted(untranslated.keys(), key=lambda x: untranslated[x]['count'], reverse=True):
            data = untranslated[term]
            recommended = RECOMMENDED_TRANSLATIONS.get(term, '')
            examples = '; '.join(data['examples'][:2]) if data['examples'] else ''
            f.write(f"{term} => {recommended}  # {data['count']} 次 ({examples})\n")
    
    print(f"\n对照表已保存至: {output_file}")
    print(f"共 {len(untranslated)} 个专有名词")


def fix_from_glossary(srt_path, glossary_file, output_path):
    """基于对照表修订"""
    print("=" * 60)
    print("专有名词修订工具 - 修订模式")
    print("=" * 60)
    
    fixes = {}
    with open(glossary_file, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            if ' => ' in line:
                parts = line.split(' => ', 1)
                term = parts[0].strip()
                trans = parts[1].strip().split(' #')[0] if len(parts) > 1 else ''
                if trans and trans != '=':
                    fixes[term] = trans
    
    if not fixes:
        print("\n对照表为空，无需修改！")
        return
    
    print(f"\n已读取 {len(fixes)} 个修订项")
    apply_fixes(srt_path, fixes, output_path)


def main():
    parser = argparse.ArgumentParser(
        description='专有名词修订工具',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python3 subtitles_fixer.py subtitle.srt --search -o glossary.txt
  python3 subtitles_fixer.py subtitle.srt --fix -g glossary.txt -O output.srt
  python3 subtitles_fixer.py subtitle.srt --fix -g glossary.txt
        """
    )
    
    parser.add_argument('input', help='输入 SRT 字幕文件')
    
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument('--search', action='store_true', help='仅检索模式')
    mode_group.add_argument('--fix', action='store_true', help='修订模式')
    
    parser.add_argument('-o', '--glossary-output', dest='glossary_output', help='对照表输出路径')
    parser.add_argument('-g', '--glossary', help='对照表文件路径')
    parser.add_argument('-O', '--output', dest='output_file', help='修订后输出文件路径')
    
    args = parser.parse_args()
    
    input_path = args.input
    if not os.path.exists(input_path):
        print(f"错误: 文件不存在: {input_path}")
        sys.exit(1)
    
    if args.search:
        if not args.glossary_output:
            print("错误: --search 模式需要 -o 参数")
            sys.exit(1)
        search_only(input_path, args.glossary_output)
    elif args.fix:
        if not args.glossary:
            print("错误: --fix 模式需要 -g 参数")
            sys.exit(1)
        output_path = args.output_file or input_path
        fix_from_glossary(input_path, args.glossary, output_path)
    else:
        print("请使用 --search 或 --fix 模式")


if __name__ == '__main__':
    import os
    try:
        main()
    except KeyboardInterrupt:
        print("\n用户取消")
        sys.exit(1)
    except Exception as e:
        print(f"错误: {e}")
        sys.exit(1)
