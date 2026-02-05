#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
translate_subtitle.py - 使用 LLM 翻译字幕为中英文双语

功能:
- 读取 SRT/ASS 格式的字幕文件
- 调用 LLM API 翻译为中文
- 生成双语字幕文件（保留原格式）

用法:
    python translate_subtitle.py <字幕文件> [选项]
    python translate_subtitle.py <视频文件> --extract --embed --output <输出视频>

选项:
    --model MODEL          LLM 模型名称 (默认: gpt-4o)
    --api-key KEY          API 密钥 (默认: 从环境变量读取)
    --api-base URL         API 基础 URL
    --batch-size N         每批处理的字幕条数 (默认: 10)
    --output FILE          输出文件路径
    --extract              从视频提取字幕
    --embed                将字幕封装到视频
    --format FORMAT        字幕格式: srt/ass (默认: 保持原格式)
    --help                 显示帮助信息
"""

import argparse
import asyncio
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

# 配置
DEFAULT_MODEL = os.environ.get("LLM_MODEL", "gpt-4o")

# 支持多种 LLM 服务
PROVIDERS = {
    "openai": {
        "api_base": os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1"),
        "api_key_env": "OPENAI_API_KEY",
        "default_model": "gpt-4o",
    },
    "ollama": {
        "api_base": os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434/v1"),
        "api_key_env": "",  # Ollama 不需要 API key
        "default_model": "qwen3:8b",
    },
    "minimax": {
        "api_base": os.environ.get("MINIMAX_API_BASE", "https://api.minimax.chat/v1"),
        "api_key_env": "MINIMAX_API_KEY",
        "default_model": "MiniMax-M2.1",
    },
    "anthropic": {
        "api_base": os.environ.get("ANTHROPIC_API_BASE", "https://api.anthropic.com/v1"),
        "api_key_env": "ANTHROPIC_API_KEY",
        "default_model": "claude-sonnet-4-20250514",
    },
}

def get_provider_config(provider: str = None):
    """获取指定或默认的 provider 配置"""
    if provider:
        provider = provider.lower()
        if provider not in PROVIDERS:
            raise ValueError(f"不支持的 provider: {provider}，可选: {list(PROVIDERS.keys())}")
        return PROVIDERS[provider]
    
    # 自动检测: 检查各 API key 是否配置
    if os.environ.get("OLLAMA_BASE_URL") or os.environ.get("OLLAMA_MODEL"):
        return PROVIDERS["ollama"]
    if os.environ.get("MINIMAX_API_KEY"):
        return PROVIDERS["minimax"]
    if os.environ.get("OPENAI_API_KEY"):
        return PROVIDERS["openai"]
    if os.environ.get("ANTHROPIC_API_KEY"):
        return PROVIDERS["anthropic"]
    
    # 默认使用 Ollama（本地部署）
    return PROVIDERS["ollama"]

# 提示词模板
TRANSLATE_PROMPT = """你是一个专业的字幕翻译。请将以下英文字幕翻译成中文，生成双语字幕。

要求:
1. 翻译要准确、流畅，符合中文表达习惯
2. 保持原文的语气和情感
3. 双语格式: 英文在上，中文在下
4. 字幕长度要适合屏幕显示
5. 专有名词保持英文或按约定翻译

输出格式（JSON数组）:
[
    {{"original": "原文", "translated": "译文"}}
]

字幕内容:
{content}

只输出JSON，不要其他内容。"""


class SubtitleTranslator:
    """字幕翻译器"""
    
    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = None,
        api_base: str = None,
        batch_size: int = 10,
        provider: str = None,
    ):
        # 获取 provider 配置
        provider_config = get_provider_config(provider)
        
        # 确定 API key
        self.api_key = api_key or os.environ.get(provider_config["api_key_env"], "") if provider_config["api_key_env"] else ""
        if not self.api_key and provider != "ollama":
            raise ValueError(f"请设置 API 密钥: export {provider_config['api_key_env']}='your-key'")
        
        # 确定模型
        self.model = model or os.environ.get("OLLAMA_MODEL", provider_config["default_model"])
        
        # 确定 API base
        self.api_base = api_base or provider_config["api_base"]
        
        self.batch_size = batch_size
        self.provider = provider or "ollama"  # 默认使用 Ollama
    
    async def translate_batch(self, subtitles: List[dict]) -> List[dict]:
        """翻译一批字幕"""
        if not subtitles:
            return subtitles
        
        # 准备翻译内容
        content = "\n---BLOCK---\n".join([
            sub["original"] for sub in subtitles
        ])
        
        prompt = TRANSLATE_PROMPT.format(content=content)
        
        # 调用 API（这里使用 OpenAI 格式，可以适配其他 API）
        try:
            import aiohttp
        except ImportError:
            # 同步回退
            return self._translate_batch_sync(subtitles)
        
        async with aiohttp.ClientSession() as session:
            headers = {
                "Content-Type": "application/json",
            }
            
            # Ollama 不需要 Authorization header
            if self.provider != "ollama":
                headers["Authorization"] = f"Bearer {self.api_key}"
            
            # OllAMA 使用不同的 payload 格式（无 max_tokens，改用 max_completion_tokens）
            if self.provider == "ollama":
                payload = {
                    "model": self.model,
                    "messages": [
                        {"role": "system", "content": "你是一个专业字幕翻译助手。"},
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": 0.3,
                    "options": {
                        "num_predict": 2000
                    },
                    "stream": False,
                }
            elif self.provider == "minimax":
                headers["Authorization"] = f"Bearer {self.api_key}"
                payload = {
                    "model": self.model,
                    "messages": [
                        {"role": "system", "content": "你是一个专业字幕翻译助手。"},
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": 0.3,
                    "max_output_tokens": 2000,
                }
            else:
                payload = {
                    "model": self.model,
                    "messages": [
                        {"role": "system", "content": "你是一个专业字幕翻译助手。"},
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": 0.3,
                    "max_tokens": 2000,
                }
            
            async with session.post(
                f"{self.api_base}/chat/completions",
                headers=headers,
                json=payload,
            ) as response:
                if response.status != 200:
                    error = await response.text()
                    raise Exception(f"API 错误: {response.status} - {error}")
                
                result = await response.json()
                translated_text = result["choices"][0]["message"]["content"]
        
        # 清理 thinking 内容（如 MiniMax 的思考过程）
        # 移除 ```json ... ``` 或 ```...``` 包裹的内容
        cleaned_text = re.sub(r'```json\s*', '', translated_text, flags=re.DOTALL)
        cleaned_text = re.sub(r'```\s*', '', cleaned_text)
        
        # 移除 "这是一个简单的..." 等 thinking 前缀
        cleaned_text = re.sub(r'^[\s\S]*?```\s*\n', '', cleaned_text)
        
        # 解析返回的 JSON
        try:
            translated = json.loads(cleaned_text)
            # 确保返回数量匹配
            if len(translated) != len(subtitles):
                # 如果数量不匹配，尝试修复
                translated = self._fix_translation_count(subtitles, translated)
        except json.JSONDecodeError:
            # 尝试提取 JSON 数组
            json_match = re.search(r'\[.*\]', cleaned_text, re.DOTALL)
            if json_match:
                try:
                    translated = json.loads(json_match.group())
                except json.JSONDecodeError:
                    # 回退: 每行一一对应
                    translated = self._simple_parse(cleaned_text, len(subtitles))
            else:
                raise Exception(f"无法解析翻译结果: {cleaned_text[:200]}")
        
        # 合并原文字幕和翻译
        result = []
        for i, sub in enumerate(subtitles):
            if i < len(translated):
                result.append({
                    "start": sub["start"],
                    "end": sub["end"],
                    "original": sub["original"],
                    "translated": translated[i].get("translated", translated[i].get("translation", "")),
                })
            else:
                result.append(sub)
        
        return result
    
    def _translate_batch_sync(self, subtitles: List[dict]) -> List[dict]:
        """同步翻译（备选方案）"""
        content = "\n---BLOCK---\n".join([
            sub["original"] for sub in subtitles
        ])
        
        prompt = TRANSLATE_PROMPT.format(content=content)
        
        import openai
        client = openai.OpenAI(api_key=self.api_key, base_url=self.api_base)
        
        response = client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": "你是一个专业字幕翻译助手。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0.3,
        )
        
        translated_text = response.choices[0].message.content
        
        try:
            translated = json.loads(translated_text)
        except json.JSONDecodeError:
            json_match = re.search(r'\[.*\]', translated_text, re.DOTALL)
            if json_match:
                translated = json.loads(json_match.group())
            else:
                return subtitles
        
        result = []
        for i, sub in enumerate(subtitles):
            if i < len(translated):
                result.append({
                    "start": sub["start"],
                    "end": sub["end"],
                    "original": sub["original"],
                    "translated": translated[i].get("translated", ""),
                })
            else:
                result.append(sub)
        
        return result
    
    def _fix_translation_count(self, originals: List[dict], translated: List[dict]) -> List[dict]:
        """修复翻译数量不匹配的问题"""
        result = []
        for i, sub in enumerate(originals):
            if i < len(translated):
                result.append(translated[i])
            else:
                # 使用最后一个翻译结果或原文
                if translated:
                    result.append(translated[-1])
                else:
                    result.append({"translated": ""})
        return result
    
    def _simple_parse(self, text: str, expected_count: int) -> List[dict]:
        """简单解析（当 JSON 解析失败时）- 尝试多种格式"""
        result = []

        # 尝试格式1: JSON 数组中的对象 {"original": "...", "translated": "..."}
        lines = [line.strip() for line in text.strip().split('\n') if line.strip()]
        for line in lines:
            # 尝试解析为完整的 JSON 对象
            try:
                if line.startswith('{') and line.endswith('}'):
                    item = json.loads(line)
                    if isinstance(item, dict) and "translated" in item:
                        result.append(item)
                        continue
            except json.JSONDecodeError:
                pass

            # 尝试提取 "translated" 字段
            match = re.search(r'"translated"\s*:\s*"([^"]*)"', line)
            if match:
                original_match = re.search(r'"original"\s*:\s*"([^"]*)"', line)
                result.append({
                    "original": original_match.group(1) if original_match else "",
                    "translated": match.group(1)
                })

        # 如果还是没找到，尝试按行翻译（非 JSON 格式）
        if len(result) < expected_count // 2:
            # 将原文按行分割，每行作为一条翻译
            original_lines = [l.strip() for l in text.strip().split('\n') if l.strip() and not l.startswith('[') and not l.startswith('{')]
            for i, line in enumerate(original_lines[:expected_count]):
                result.append({
                    "original": line,
                    "translated": ""  # 无法解析时留空
                })

        return result[:expected_count]
    
    async def translate_file(self, input_path: str, output_path: Optional[str] = None) -> str:
        """翻译整个字幕文件"""
        input_path = Path(input_path)
        
        if not input_path.exists():
            raise FileNotFoundError(f"文件不存在: {input_path}")
        
        # 检测格式
        if input_path.suffix.lower() == '.ass':
            subtitles = self._parse_ass(input_path)
        else:
            subtitles = self._parse_srt(input_path)
        
        print(f"加载了 {len(subtitles)} 条字幕")
        
        # 分批翻译
        results = []
        for i in range(0, len(subtitles), self.batch_size):
            batch = subtitles[i:i + self.batch_size]
            print(f"翻译批次 {i // self.batch_size + 1}/{(len(subtitles) + self.batch_size - 1) // self.batch_size}...")
            
            translated = await self.translate_batch(batch)
            results.extend(translated)
            
            # 避免 API 限流
            await asyncio.sleep(0.5)
        
        # 确定输出路径
        if output_path is None:
            output_path = input_path.parent / f"{input_path.stem}.zh{input_path.suffix}"
        
        # 写入输出文件
        if input_path.suffix.lower() == '.ass':
            self._write_ass(results, output_path, input_path)
        else:
            self._write_srt(results, output_path)
        
        print(f"✓ 翻译完成: {output_path}")
        return str(output_path)
    
    def _parse_srt(self, path: Path) -> List[dict]:
        """解析 SRT 文件"""
        subtitles = []
        content = path.read_text(encoding='utf-8')
        
        # 分割字幕块
        blocks = re.split(r'\n\n+', content.strip())
        
        for block in blocks:
            lines = block.strip().split('\n')
            if len(lines) < 3:
                continue
            
            # 解析时间码
            time_match = re.match(r'(\d{2}:\d{2}:\d{2},\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2},\d{3})', lines[1])
            if not time_match:
                continue
            
            start = time_match.group(1)
            end = time_match.group(2)
            original = '\n'.join(lines[2:])
            
            subtitles.append({
                "start": start,
                "end": end,
                "original": original,
            })
        
        return subtitles
    
    def _parse_ass(self, path: Path) -> List[dict]:
        """解析 ASS 文件"""
        subtitles = []
        content = path.read_text(encoding='utf-8')
        
        in_events = False
        for line in content.split('\n'):
            line = line.strip()
            
            if line.startswith('[Events]'):
                in_events = True
                continue
            
            if in_events and line.startswith('Dialogue:'):
                # 解析 ASS 字幕行
                parts = line.split(',', 9)
                if len(parts) >= 10:
                    start = parts[1]
                    end = parts[2]
                    original = parts[9]
                    subtitles.append({
                        "start": start,
                        "end": end,
                        "original": original,
                    })
        
        return subtitles
    
    def _write_srt(self, subtitles: List[dict], output_path: Path):
        """写入 SRT 文件（双语格式）"""
        lines = []
        for i, sub in enumerate(subtitles, 1):
            lines.append(str(i))
            lines.append(f"{sub['start']} --> {sub['end']}")
            lines.append(sub['original'])
            if sub.get('translated'):
                lines.append(sub['translated'])
            lines.append('')
        
        output_path.write_text('\n'.join(lines), encoding='utf-8')
    
    def _write_ass(self, subtitles: List[dict], output_path: Path, original_path: Path):
        """写入 ASS 文件（双语格式）"""
        original_content = original_path.read_text(encoding='utf-8')
        
        # 保持 ASS 头信息
        header_lines = []
        events_lines = ['[Events]']
        events_lines.append('Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text')
        
        in_events = False
        for line in original_content.split('\n'):
            if line.startswith('[Events]'):
                in_events = True
                continue
            
            if not in_events:
                header_lines.append(line)
            elif line.startswith('Format:') or line.startswith('Style:'):
                # 保留样式定义
                pass
            elif line.startswith('Dialogue:'):
                # 跳过原始对话行
                pass
        
        # 生成新的对话行（双语）
        for sub in subtitles:
            text = sub['original']
            if sub.get('translated'):
                # 双语格式: 原文 \N 中文翻译
                text = f"{sub['original']}\\N{sub['translated']}"
            
            dialogue = f"Dialogue: 0,{sub['start']},{sub['end']},Default,,0,0,0,,{text}"
            events_lines.append(dialogue)
        
        # 写入文件
        output_path.write_text(
            '\n'.join(header_lines + events_lines),
            encoding='utf-8'
        )


async def main():
    parser = argparse.ArgumentParser(
        description='翻译字幕为中英文双语',
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument('input', help='字幕文件或视频文件')
    parser.add_argument('--model', default=None, help='LLM 模型 (默认: 根据 provider 自动选择)')
    parser.add_argument('--api-key', default=None, help='API 密钥')
    parser.add_argument('--api-base', default=None, help='API 基础 URL')
    parser.add_argument('--batch-size', type=int, default=10, help='每批处理的字幕条数')
    parser.add_argument('--output', '-o', help='输出文件路径')
    parser.add_argument('--extract', action='store_true', help='从视频提取字幕')
    parser.add_argument('--embed', action='store_true', help='将字幕封装到视频')
    parser.add_argument('--format', choices=['srt', 'ass'], help='字幕格式')
    parser.add_argument(
        '--provider',
        choices=['openai', 'ollama', 'minimax', 'anthropic'],
        help='LLM 服务提供商 (默认: 自动检测)'
    )
    
    args = parser.parse_args()
    
    # 提取字幕
    if args.extract:
        video_path = Path(args.input)
        if not video_path.exists():
            print(f"错误: 文件不存在: {video_path}")
            sys.exit(1)
        
        # 调用 extract 脚本
        extract_script = Path(__file__).parent / 'extract_subtitle.sh'
        result = subprocess.run(
            [str(extract_script), str(video_path)],
            capture_output=True,
            text=True
        )
        
        if result.returncode != 0:
            print(f"字幕提取失败: {result.stderr}")
            sys.exit(1)
        
        # 更新输入路径
        if args.format == 'ass':
            subtitle_path = video_path.parent / f"{video_path.stem}.eng.ass"
        else:
            subtitle_path = video_path.parent / f"{video_path.stem}.eng.srt"
        
        args.input = str(subtitle_path)
        print(f"字幕已提取: {subtitle_path}")
    
    # 翻译字幕
    provider_config = get_provider_config(args.provider)
    translator = SubtitleTranslator(
        api_key=args.api_key or os.environ.get(provider_config["api_key_env"]),
        model=args.model,
        api_base=args.api_base,
        batch_size=args.batch_size,
        provider=args.provider,
    )
    
    output_path = await translator.translate_file(args.input, args.output)
    
    # 封装字幕到视频
    if args.embed:
        video_path = Path(args.input)
        if video_path.suffix.lower() in ['.srt', '.ass']:
            # 从字幕文件名推断视频文件名
            video_path = video_path.parent / video_path.name.replace('.eng', '').replace('.zh', '')
            if not video_path.exists():
                # 尝试其他模式
                video_path = video_path.parent / f"{video_path.stem}.*"
                import glob
                matches = glob.glob(str(video_path))
                if matches:
                    video_path = Path(matches[0])
                else:
                    print(f"错误: 找不到视频文件")
                    sys.exit(1)
        
        output_video = Path(args.output) if args.output and Path(args.output).suffix.lower() in ['.mp4', '.mkv', '.mov', '.avi'] else None
        if output_video is None:
            output_video = video_path.parent / f"{video_path.stem}_subtitled{video_path.suffix}"
        
        # 调用 embed 脚本
        embed_script = Path(__file__).parent / 'embed_subtitle.sh'
        result = subprocess.run(
            [str(embed_script), str(video_path), str(output_path), str(output_video)],
            capture_output=True,
            text=True
        )
        
        if result.returncode != 0:
            print(f"字幕封装失败: {result.stderr}")
            sys.exit(1)
        
        print(f"✓ 字幕封装完成: {output_video}")
    
    print(f"\n完成! 输出文件: {output_path}")


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n用户取消")
        sys.exit(1)
    except Exception as e:
        print(f"错误: {e}")
        sys.exit(1)
