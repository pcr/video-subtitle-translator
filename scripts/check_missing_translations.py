#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
check_missing_translations.py - 检查并补译未翻译条目的工具

用法:
  # 检查并导出未翻译条目
  python3 check_missing_translations.py input.srt -o missing.txt

  # 使用模型自动翻译未翻译条目
  python3 check_missing_translations.py input.srt --translate -o output.srt

  # 从指定条目开始检查
  python3 check_missing_translations.py input.srt --start 100 -o missing.txt

  # 合并手动补译结果
  python3 check_missing_translations.py input.srt --merge missing_filled.txt -o output.srt
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

import requests


# Ollama 配置
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434/api/chat")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen3:8b")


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


def split_bilingual(content_lines):
    """分离原文和译文行"""
    original_lines = []
    translated_lines = []
    found_translation = False
    
    for line in content_lines:
        if re.search('[\u4e00-\u9fff]', line):
            found_translation = True
            translated_lines.append(line)
        elif not found_translation:
            original_lines.append(line)
    
    return original_lines, translated_lines


def check_missing_translations(srt_path, start_idx=1):
    """检查未翻译的条目（连带前一条）
    
    返回:
        list: 未翻译条目的列表，每个元素包含 idx, original, translated, context
    """
    subtitles = parse_srt_blocks(srt_path)
    missing = []
    processed_indices = set()  # 记录已处理的条目
    
    for sub in subtitles:
        if sub['idx'] < start_idx:
            continue
        
        if sub['idx'] in processed_indices:
            continue
        
        original, translated = split_bilingual(sub['content'])
        
        # 检查是否未翻译
        is_missing = False
        
        # 情况1: 译文为空
        if not translated:
            is_missing = True
            missing_type = "译文为空"
        # 情况2: 译文与原文完全相同（可能是复制错误）
        elif len(original) == len(translated) == 1 and original[0].strip() == translated[0].strip():
            is_missing = True
            missing_type = "译文与原文相同"
        # 情况3: 译文全是英文（未翻译）
        elif translated and all(not re.search('[\u4e00-\u9fff]', line) for line in translated):
            is_missing = True
            missing_type = "译文无中文"
        # 情况4: 译文明显不完整（比原文短很多）
        elif len(translated) < len(original) * 0.3:
            is_missing = True
            missing_type = "译文过短"
        
        if is_missing:
            # 连带前一条一起
            entries_to_translate = [sub]
            
            # 找前一条
            current_idx_val = sub['idx']
            prev_sub = None
            for s in subtitles:
                if s['idx'] < current_idx_val:
                    prev_sub = s
                    break
            
            if prev_sub and prev_sub['idx'] not in processed_indices:
                prev_orig, prev_trans = split_bilingual(prev_sub['content'])
                # 检查前一条是否也需要翻译（未翻译或翻译质量差）
                prev_needs_translation = (
                    not prev_trans or  # 译文为空
                    (prev_trans and all(not re.search('[\u4e00-\u9fff]', line) for line in prev_trans))  # 译文无中文
                )
                if prev_needs_translation:
                    entries_to_translate.insert(0, prev_sub)  # 前一条放在前面
                    processed_indices.add(prev_sub['idx'])
            
            processed_indices.add(sub['idx'])
            
            missing.append({
                'idx': sub['idx'],
                'entries': entries_to_translate,  # 包含前一条和当前条
                'missing_type': missing_type
            })
    
    return missing


def export_missing(srt_path, output_file, start_idx=1, context_before=2, context_after=2):
    """导出未翻译条目及上下文（连带前一条）"""
    subtitles = parse_srt_blocks(srt_path)
    missing = check_missing_translations(srt_path, start_idx)
    
    if not missing:
        print("\n✅ 未发现未翻译的条目！")
        return
    
    # 构建索引
    idx_map = {sub['idx']: i for i, sub in enumerate(subtitles)}
    
    with open(output_file, 'w', encoding='utf-8') as f:
        f.write("# 未翻译条目导出文件\n")
        f.write("# 格式: 【条目N】原文 -> 译文\n")
        f.write("# 请在每行的译文部分填入翻译\n")
        f.write("# 保留【条目N】标记，便于后续合并\n")
        f.write("# 注意：已连带前一条一起导出\n")
        f.write("# 使用说明:\n")
        f.write("#   1. 在每行的 \"->\" 后面填入译文\n")
        f.write("#   2. 保留【条目N】标记\n")
        f.write("#   3. 不需要翻译的行可以删除整行\n")
        f.write("#   4. 完成后使用 --merge 模式合并\n")
        f.write("\n")
        
        for item in missing:
            target_idx = item['idx']
            entries = item['entries']
            
            for entry in entries:
                idx = entry['idx']
                orig = '\n'.join(entry['original']) if entry['original'] else '(无原文)'
                trans = '\n'.join(entry['translated']) if entry['translated'] else '(未翻译)'
                
                # 查找上下文
                actual_idx = idx_map.get(idx, -1)
                ctx_before = []
                ctx_after = []
                
                for i in range(max(0, actual_idx - context_before), actual_idx):
                    ctx_sub = subtitles[i]
                    ctx_before.append(f"  【上下文-{ctx_sub['idx']}】{ctx_sub['content'][0] if ctx_sub['content'] else ''}")
                
                for i in range(actual_idx + 1, min(len(subtitles), actual_idx + context_after + 1)):
                    ctx_sub = subtitles[i]
                    ctx_after.append(f"  【上下文-{ctx_sub['idx']}】{ctx_sub['content'][0] if ctx_sub['content'] else ''}")
                
                f.write(f"# 条目 {idx} ({entry['start']} --> {entry['end']})\n")
                
                for ctx in ctx_before:
                    f.write(f"{ctx}\n")
                
                f.write(f"【条目{idx}】\n")
                f.write(f"{orig}\n")
                f.write(f"->\n")
                f.write(f"{trans}\n")
                
                for ctx in ctx_after:
                    f.write(f"{ctx}\n")
                
                f.write("\n" + "-" * 40 + "\n\n")
    
    total_entries = sum(len(item['entries']) for item in missing)
    print(f"\n已导出 {len(missing)} 处，共 {total_entries} 个条目（含前一条）")
    print(f"输出文件: {output_file}")


def translate_with_ollama(text):
    """使用 Ollama 翻译文本"""
    try:
        response = requests.post(
            OLLAMA_URL,
            json={
                "model": OLLAMA_MODEL,
                "messages": [
                    {
                        "role": "system",
                        "content": "你是一个专业翻译。将英文台词翻译成中文口语，保持角色语气和情感。翻译要自然流畅，符合中文表达习惯。只输出翻译结果，不要解释。"
                    },
                    {
                        "role": "user",
                        "content": f"翻译以下英文台词到中文：\n\n{text}"
                    }
                ],
                "stream": False,
                "think": False
            },
            timeout=600  # 10分钟超时
        )
        
        if response.status_code == 200:
            result = response.json()
            return result.get("message", {}).get("content", "").strip()
        else:
            print(f"  API 错误: {response.status_code}")
            return None
    except Exception as e:
        print(f"  请求异常: {e}")
        return None


def translate_missing_entries(srt_path, output_path, start_idx=1, batch_size=10):
    """使用模型翻译未翻译的条目（连带前一条）"""
    print("=" * 60)
    print("自动补译模式（连带前一条）")
    print("=" * 60)
    
    subtitles = parse_srt_blocks(srt_path)
    missing = check_missing_translations(srt_path, start_idx)
    
    if not missing:
        print("\n✅ 未发现未翻译的条目！")
        return
    
    # 构建索引
    idx_map = {sub['idx']: i for i, sub in enumerate(subtitles)}
    
    total_entries = sum(len(item['entries']) for item in missing)
    print(f"\n发现 {len(missing)} 处需补译，共 {total_entries} 个条目（含前一条）")
    print(f"使用模型: {OLLAMA_MODEL}")
    print()
    
    # 处理每一处
    for item_idx, item in enumerate(missing):
        target_idx = item['idx']
        entries = item['entries']
        
        print(f"[{item_idx+1}/{len(missing)}] 处理条目 {target_idx} (含 {len(entries)} 条)...")
        
        for entry in entries:
            entry_idx = entry['idx']
            original = '\n'.join(entry['original']) if entry['original'] else ""
            
            print(f"    翻译条目 {entry_idx}...", end=" ")
            
            # 翻译
            translation = translate_with_ollama(original)
            
            if translation:
                actual_idx = idx_map.get(entry_idx, -1)
                if actual_idx >= 0:
                    # 替换译文（删除旧译文，添加新译文）
                    orig, trans = split_bilingual(subtitles[actual_idx]['content'])
                    subtitles[actual_idx]['content'] = orig + [translation]
                    print("✓")
            else:
                print("✗")
    
    print(f"\n补译完成")
    
    # 保存
    with open(output_path, 'w', encoding='utf-8') as f:
        for sub in subtitles:
            f.write(f"{sub['idx']}\n{sub['start']} --> {sub['end']}\n")
            f.write('\n'.join(sub['content']))
            f.write('\n\n')
    
    print(f"输出文件: {output_path}")


def merge_translations(srt_path, merge_file, output_path):
    """合并补译结果（支持多条目）"""
    subtitles = parse_srt_blocks(srt_path)
    
    # 读取补译文件
    with open(merge_file, 'r', encoding='utf-8') as f:
        content = f.read()
    
    # 解析补译条目
    # 格式: 【条目N】... -> 新译文
    filled_translations = {}
    current_idx = None
    
    for line in content.split('\n'):
        line = line.strip()
        
        # 检测条目开始
        match = re.match(r'【条目(\d+)】', line)
        if match:
            current_idx = int(match.group(1))
            continue
        
        # 检测翻译
        if current_idx and '->' in line:
            parts = line.split('->', 1)
            if len(parts) == 2 and parts[1].strip():
                # 检查译文是否被修改
                new_trans = parts[1].strip()
                if new_trans and new_trans != '(未翻译)' and new_trans != '(无原文)':
                    filled_translations[current_idx] = new_trans
            continue
    
    # 应用翻译
    updated_count = 0
    for sub in subtitles:
        if sub['idx'] in filled_translations:
            new_trans = filled_translations[sub['idx']]
            original, translated = split_bilingual(sub['content'])
            
            # 替换译文部分
            if translated:
                translated[0] = new_trans
            else:
                translated = [new_trans]
            
            # 重建 content
            sub['content'] = original + translated
            updated_count += 1
    
    # 保存
    with open(output_path, 'w', encoding='utf-8') as f:
        for sub in subtitles:
            f.write(f"{sub['idx']}\n{sub['start']} --> {sub['end']}\n")
            f.write('\n'.join(sub['content']))
            f.write('\n\n')
    
    print(f"\n完成！")
    print(f"已更新 {updated_count} 个条目")
    print(f"输出文件: {output_path}")


def main():
    parser = argparse.ArgumentParser(
        description='检查并补译未翻译的字幕条目',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 检查并导出未翻译条目
  python3 check_missing_translations.py subtitle.srt -o missing.txt

  # 使用模型自动翻译未翻译条目
  python3 check_missing_translations.py subtitle.srt --translate -o output.srt

  # 从第100条开始自动翻译
  python3 check_missing_translations.py subtitle.srt --translate --start 100 -o output.srt

  # 合并手动补译结果
  python3 check_missing_translations.py subtitle.srt --merge missing_filled.txt -o output.srt
        """
    )
    
    parser.add_argument('input', help='输入 SRT 字幕文件')
    
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument('--export', action='store_true', help='导出模式（默认）')
    mode_group.add_argument('--translate', action='store_true', help='自动翻译模式：使用 Ollama 翻译未翻译条目')
    mode_group.add_argument('--merge', dest='merge_file', help='合并模式: 传入已补译的文件')
    
    parser.add_argument('-o', '--output', required=True, help='输出文件路径')
    parser.add_argument('-s', '--start', type=int, default=1, help='开始检查的条目编号（默认: 1）')
    parser.add_argument('-b', '--batch', type=int, default=10, help='翻译批次大小（默认: 10）')
    parser.add_argument('--context-before', type=int, default=2, help='导出时包含的上下文条目数-之前（默认: 2）')
    parser.add_argument('--context-after', type=int, default=2, help='导出时包含的上下文条目数-之后（默认: 2）')
    
    args = parser.parse_args()
    
    input_path = args.input
    if not os.path.exists(input_path):
        print(f"错误: 文件不存在: {input_path}")
        sys.exit(1)
    
    if args.translate:
        # 自动翻译模式
        translate_missing_entries(input_path, args.output, start_idx=args.start, batch_size=args.batch)
    elif args.merge_file:
        # 合并模式
        if not os.path.exists(args.merge_file):
            print(f"错误: 补译文件不存在: {args.merge_file}")
            sys.exit(1)
        merge_translations(input_path, args.merge_file, args.output)
    else:
        # 导出模式
        export_missing(
            input_path, 
            args.output, 
            start_idx=args.start,
            context_before=args.context_before,
            context_after=args.context_after
        )


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print("\n用户取消")
        sys.exit(1)
    except Exception as e:
        print(f"错误: {e}")
        sys.exit(1)
