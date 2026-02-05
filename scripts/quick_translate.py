#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
quick_translate.py - 使用本地 Ollama 快速翻译字幕
"""

import json
import os
import re
import sys
import requests
from datetime import datetime
import argparse
from pathlib import Path

# Ollama 配置
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434/api/chat")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen3:8b")


def parse_srt(path):
    """解析 SRT 文件"""
    subtitles = []
    with open(path, 'r', encoding='utf-8') as f:
        content = f.read()
    
    blocks = re.split(r'\n\n+', content.strip())
    for block in blocks:
        lines = block.strip().split('\n')
        if len(lines) < 3:
            continue
        
        time_match = re.match(r'(\d{2}:\d{2}:\d{2},\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2},\d{3})', lines[1])
        if not time_match:
            continue
        
        original = '\n'.join(lines[2:])
        # 清理控制字符
        original = re.sub(r'[\x00-\x09\x0b-\x1f]', '', original)
        subtitles.append({
            'start': time_match.group(1),
            'end': time_match.group(2),
            'original': original
        })
    
    return subtitles


def parse_existing_srt(path):
    """解析已存在的双语 SRT"""
    existing = {}
    if not os.path.exists(path):
        return existing
    
    with open(path, 'r', encoding='utf-8') as f:
        content = f.read()
    
    blocks = re.split(r'\n\n+', content.strip())
    for block in blocks:
        lines = block.strip().split('\n')
        if len(lines) < 4:
            continue
        
        time_match = re.match(r'(\d+)\n(\d{2}:\d{2}:\d{2},\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2},\d{3})', '\n'.join(lines[:3]))
        if time_match:
            idx = int(time_match.group(1))
            translated = lines[-1] if lines[-1] else ""
            existing[idx] = translated
    
    return existing


def merge_adjacent_items(results):
    """合并相邻的 original 和 translated item"""
    merged = []
    i = 0
    while i < len(results):
        item = results[i]
        has_orig = bool(item.get('original') and str(item.get('original')).strip())
        has_trans = bool(item.get('translated') and str(item.get('translated')).strip())
        
        if has_orig and not has_trans and i + 1 < len(results):
            next_item = results[i + 1]
            next_has_orig = bool(next_item.get('original') and str(next_item.get('original')).strip())
            next_has_trans = bool(next_item.get('translated') and str(next_item.get('translated')).strip())
            
            if next_has_trans and not next_has_orig:
                merged.append({
                    'original': item['original'],
                    'translated': next_item['translated']
                })
                i += 2
                continue
        
        if has_trans and not has_orig:
            i += 1
            continue
        
        merged.append(item)
        i += 1
    
    return merged


def extract_multiple_json_objects(text):
    """从 JSON 中提取翻译结果 (无方括号格式)"""
    results = []
    
    orig_pattern = r'"original"\s*:\s*"([^"]+)"'
    trans_pattern = r'"translated"\s*:\s*"([^"]+)"'
    
    orig_matches = re.findall(orig_pattern, text)
    trans_matches = re.findall(trans_pattern, text)
    
    for i, orig in enumerate(orig_matches):
        if i < len(trans_matches):
            results.append({
                'original': orig.strip(),
                'translated': trans_matches[i].strip()
            })
        else:
            results.append({
                'original': orig.strip(),
                'translated': ''
            })
    
    if results and len(results) >= len(orig_matches) * 0.8:
        merged = merge_adjacent_items(results)
        if len(merged) < len(results):
            return merged
        return results
    
    return results


def normalize(text):
    """标准化文本用于匹配"""
    text = text.lower()
    text = text.replace('\\\\', '\\')
    text = text.replace('\\/', '/')
    text = text.replace('\\"', '"')
    text = text.replace("\\'", "'")
    text = re.sub(r'\\n', ' ', text)
    text = text.replace('\n', ' ')
    text = re.sub(r'\{\\[a-z0-9&()\[\],]+\}', '', text)  # 移除 {\xxx} 格式标签
    text = re.sub(r'<\/?[a-zA-Z0-9]+\/?>', '', text)    #移除Html标签
    text = re.sub(r'\\', ' ', text)  # 移除反斜杠
    text = re.sub(r'[\x00-\x09\x0b-\x1f]', '', text)  # 移除控制字符（bell \x07 等）
    text = text.replace('  ', ' ').strip()
    text = text.strip('.,-\'"()[]')
    return text


def translate_batch_with_retry(subtitles, start_idx=0, log_file=None, max_retries=2):
    """翻译一批字幕，支持重试"""
    for retry in range(max_retries + 1):
        texts = [s['original'].replace('\n', '\\n') for s in subtitles]
        texts_json = json.dumps(texts, ensure_ascii=False)
        
        payload = {
            "model": OLLAMA_MODEL,
            "messages": [
                {"role": "system", "content": "你是字幕翻译助手。翻译字幕为中文。\n\n【JSON Schema】\n{\"type\": \"array\", \"items\": { \"type\": \"object\", \"properties\": { \"original\": { \"type\": \"string\" }, \"translated\": { \"type\": \"string\" } }, \"required\": [\"original\", \"translated\"] } }\n\n【要求】\n1. 只输出JSON数组，不要有额外文字\n2. 每个对象必须有 original 和 translated 字段\n3. 不要拆分或省略条目\n\n【示例】\n[{\"original\":\"Hello\",\"translated\":\"你好\"},{\"original\":\"Good night\\nworld\",\"translated\":\"晚安\\n世界\"}]"},
                {"role": "user", "content": "翻译以下字幕（共{}条）：\n{}".format(len(texts), texts_json)}
            ],
            "stream": False,
            "think": False,
            "keep_alive": "5m",
            "options": {"num_predict": 4000}
        }
        
        raw_output = None
        
        try:
            resp = requests.post(OLLAMA_URL, json=payload, timeout=180)
            resp.raise_for_status()
            data = resp.json()
            content = data.get('message', {}).get('content', '')
            raw_output = content
            
            if log_file:
                with open(log_file, 'a', encoding='utf-8') as f:
                    if retry > 0:
                        f.write(f"\n=== 重试 {retry}/{max_retries} ===\n")
                    f.write(f"=== 批次 {start_idx // len(subtitles) + 1} ({start_idx + 1}-{start_idx + len(subtitles)}) ===\n")
                    f.write(f"原文: {texts_json}\n")
                    f.write(f"原始输出:\n{content}\n")
                    f.write("---\n")
            
            try:
                result = json.loads(content)
                if isinstance(result, list):
                    print(f"(调试: JSON解析成功, {len(result)} 条)", end=" ", flush=True)
                    
                    # 处理每个条目
                    for item in result:
                        if isinstance(item, dict):
                            item['original'] = (item.get('original') or '').replace('\\n', '\n')
                            item['translated'] = (item.get('translated') or '').replace('\\n', '\n')
                    
                    # 合并相邻条目
                    merged = merge_adjacent_items(result)
                    if len(merged) < len(result):
                        result = merged
                    
                    # 检查空译文
                    missing = []
                    for idx, item in enumerate(result):
                        if not item.get('translated') or not str(item['translated']).strip():
                            missing.append(idx)
                    
                    if missing:
                        msg = f"⚠️ {len(missing)} 条缺失译文: {missing}"
                        print(msg, end=" ", flush=True)
                        if log_file:
                            with open(log_file, 'a', encoding='utf-8') as f:
                                f.write(msg + "\n")
                        if retry < max_retries:
                            print("重试...")
                            continue
                        else:
                            print("使用现有结果")
                    
                    verified = verify_and_fix_results(subtitles, result)
                    
                    empty = [i for i, r in enumerate(verified) if not r.get('translated') or not str(r['translated']).strip()]
                    if empty:
                        msg = f"⚠️ {len(empty)} 条空译文: {empty}"
                        print(msg, end=" ", flush=True)
                        if log_file:
                            with open(log_file, 'a', encoding='utf-8') as f:
                                f.write(msg + "\n")
                        if retry < max_retries:
                            print("重试...")
                            continue
                        else:
                            print("使用现有结果")
                    elif len(verified) < len(subtitles):
                        print(f"⚠️ 结果不足 {len(verified)}/{len(subtitles)}")
                    else:
                        print("✅")
                    
                    return verified
                    
            except json.JSONDecodeError:
                print(f"(调试: JSON解析失败)", end=" ", flush=True)
                # JSON 解析失败，尝试备用提取方法
                results = extract_multiple_json_objects(content)

            if results:
                print(f"(调试: 提取结果, {len(results)} 条)", end=" ", flush=True)
                
                # 数量不匹配时重试（避免截断导致错位）
                if len(results) != len(subtitles):
                    if retry < max_retries:
                        print(f"⚠️ 数量不匹配 {len(results)}/{len(subtitles)}，重试...")
                        continue
                    else:
                        print(f"⚠️ 数量不匹配 {len(results)}/{len(subtitles)}，使用现有结果")
                
                verified = verify_and_fix_results(subtitles, results)
                
                empty = [i for i, r in enumerate(verified) if not r.get('translated') or not str(r['translated']).strip()]
                if empty:
                    if retry < max_retries:
                        print(f"⚠️ 空译文 {len(empty)} 条，重试...")
                        continue
                    print("使用现有结果")
                elif len(verified) < len(subtitles):
                    print(f"⚠️ 结果不足 {len(verified)}/{len(subtitles)}")
                else:
                    print("✅")
                
                return verified
            
            if retry < max_retries:
                print("⚠️ 解析失败，重试...")
                continue
            else:
                print("❌ 解析失败")
                return None
            
        except Exception as e:
            print(f"  API 错误: {e}", file=sys.stderr)
            if retry < max_retries:
                print(f"⚠️ 重试中...")
                continue
            return None
    
    return None


def verify_and_fix_results(subtitles, results):
    """核对译文与原文，确保一一对应"""
    # 如果数量一致，尝试顺序配对（信任模型按顺序翻译）
    if len(subtitles) == len(results):
        # 计算有多少条能通过 normalize 匹配
        matches = 0
        for sub, r in zip(subtitles, results):
            original = sub['original'].strip()
            r_orig = (r.get('original') or '').strip()
            
            if normalize(original) == normalize(r_orig):
                matches += 1
            elif len(normalize(original)) >= 3 and len(normalize(r_orig)) >= 3:
                if normalize(original) in normalize(r_orig) or normalize(r_orig) in normalize(original):
                    matches += 1
        
        # 如果超过 60% 能匹配，按顺序配对
        if matches >= len(subtitles) * 0.6:
            return [
                {'original': sub['original'], 'translated': r.get('translated', '')}
                for sub, r in zip(subtitles, results)
            ]
    
    # 否则使用严格匹配
    verified = []
    used = set()
    
    for sub in subtitles:
        original = sub['original'].strip()
        expected = normalize(original)
        
        matched = None
        
        for j, r in enumerate(results):
            if j in used:
                continue
            
            r_orig = (r.get('original') or '').strip()
            r_trans = (r.get('translated') or '').strip()
            
            if not r_orig and r_trans:
                r_orig = r_trans
                r_trans = ''
            
            if normalize(r_orig) == expected:
                matched = {'original': original, 'translated': r_trans}
                used.add(j)
                break
            elif len(normalize(r_orig)) >= 3 and len(expected) >= 3:
                if normalize(r_orig) in expected or expected in normalize(r_orig):
                    matched = {'original': original, 'translated': r_trans}
                    used.add(j)
                    break
        
        if matched:
            verified.append(matched)
        else:
            verified.append({'original': original, 'translated': ''})
    
    return verified


def write_srt_batch(subtitles, translations, output_path, start_idx=0, mode='a'):
    """写入一批翻译结果"""
    with open(output_path, mode, encoding='utf-8') as f:
        for i, (sub, trans) in enumerate(zip(subtitles, translations), start=start_idx + 1):
            trans_text = trans.get('translated', '') if isinstance(trans, dict) else str(trans)
            f.write(f"{i}\n{sub['start']} --> {sub['end']}\n{sub['original']}\n{trans_text}\n\n")


def main():
    parser = argparse.ArgumentParser(description='使用 Ollama 翻译字幕')
    parser.add_argument('input', help='输入 SRT 字幕文件')
    parser.add_argument('-o', '--output', help='输出文件路径')
    parser.add_argument('-b', '--batch', type=int, default=12, help='批次大小')
    parser.add_argument('-s', '--start', type=int, help='起始位置')
    parser.add_argument('-f', '--force', action='store_true', help='强制重新翻译')
    parser.add_argument('-l', '--log', help='日志文件路径')
    
    args = parser.parse_args()
    
    input_path = args.input
    if not os.path.exists(input_path):
        print(f"错误: 文件不存在: {input_path}")
        sys.exit(1)
    
    if args.output:
        output_path = args.output
    else:
        base = Path(input_path)
        output_path = str(base.parent / f"{base.stem}.zh{base.suffix}")
    
    subtitles = parse_srt(input_path)
    total = len(subtitles)
    print(f"加载: {input_path}")
    print(f"字幕总数: {total} 条")
    print(f"批次大小: {args.batch}")
    print(f"输出: {output_path}")
    
    start_idx = 0
    existing = {}
    
    if not args.force and os.path.exists(output_path):
        existing = parse_existing_srt(output_path)
        if existing:
            print(f"发现已有翻译: {len(existing)} 条")
            
            if args.start is not None:
                start_idx = args.start
                print(f"从第 {start_idx + 1} 条开始 (用户指定)")
            else:
                for i in range(total - 1, -1, -1):
                    idx = i + 1
                    if idx in existing:
                        if subtitles[i]['original'].strip() in existing[idx]:
                            start_idx = i + 1
                            print(f"自动从第 {start_idx + 1} 条开始")
                            break
                else:
                    start_idx = 0
    else:
        start_idx = 0
        if args.force:
            print("模式: 强制全部重新翻译")
        else:
            print("模式: 新建")
    
    print("-" * 40)
    
    log_file = args.log
    if log_file:
        with open(log_file, 'w', encoding='utf-8') as f:
            f.write(f"翻译日志 - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"输入: {input_path}\n")
            f.write(f"输出: {output_path}\n")
            f.write(f"批次大小: {args.batch}\n")
            f.write("=" * 50 + "\n")
        print(f"日志: {log_file}")
    
    mode = 'w' if start_idx == 0 else 'a'
    
    if start_idx >= total:
        print("全部翻译已完成！")
        sys.exit(0)
    
    translated_count = 0
    
    for i in range(start_idx, total, args.batch):
        end_idx = min(i + args.batch, total)
        batch = subtitles[i:end_idx]
        batch_num = i // args.batch + 1
        
        print(f"翻译 {i+1}-{end_idx}/{total} (批次 {batch_num})...", end=" ", flush=True)
        
        if not args.force:
            need_translate = [sub for sub in batch if (i + batch.index(sub) + 1) not in existing]
            if not need_translate:
                print("⏭ 跳过")
                continue
        
        result = translate_batch_with_retry(batch, i, log_file, max_retries=2)
        
        if result and len(result) == len(batch):
            write_srt_batch(batch, result, output_path, i, mode)
            print(f"✅ {len(result)} 条")
            translated_count += len(result)
            mode = 'a'
        elif result:
            write_srt_batch(batch[:len(result)], result, output_path, i, mode)
            print(f"⚠️ {len(result)}/{len(batch)} 条")
            translated_count += len(result)
            mode = 'a'
        else:
            print("❌ 失败")
            write_srt_batch(batch, [{'translated': ''}] * len(batch), output_path, i, mode)
            mode = 'a'
    
    print("-" * 40)
    print(f"完成! 翻译: {translated_count} 条")
    print(f"输出: {output_path}")


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print("\n用户取消")
        sys.exit(1)
    except Exception as e:
        print(f"错误: {e}")
        sys.exit(1)
