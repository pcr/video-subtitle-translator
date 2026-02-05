#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
OpenClaw Skill Entry Point for Video Subtitle Translator

这个脚本作为 OpenClaw skill 的入口点，
确保 WebUI 配置的 API Key 能正确传递到翻译脚本。
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path


def get_api_key_from_env():
    """从环境变量获取 API Key（OpenClaw 会自动注入）"""
    # OpenClaw skill 配置会自动注入以下环境变量
    api_key = os.environ.get("MINIMAX_API_KEY", "")
    if api_key:
        return "minimax", api_key
    
    api_key = os.environ.get("OPENAI_API_KEY", "")
    if api_key:
        return "openai", api_key
    
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if api_key:
        return "anthropic", api_key
    
    return None, None


def main():
    parser = argparse.ArgumentParser(
        description='翻译字幕为中英文双语 (OpenClaw Skill)',
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument('input', help='字幕文件或视频文件路径')
    parser.add_argument('--provider', 
                        choices=['openai', 'minimax', 'anthropic'],
                        default='minimax',
                        help='LLM 服务提供商 (默认: minimax)')
    parser.add_argument('--extract', action='store_true', help='从视频提取字幕')
    parser.add_argument('--embed', action='store_true', help='将字幕封装到视频')
    parser.add_argument('--output', '-o', help='输出文件路径')
    parser.add_argument('--batch-size', type=int, default=10, help='每批处理的字幕条数')
    
    args = parser.parse_args()
    
    # 获取 API Key
    provider, api_key = get_api_key_from_env()
    
    if not api_key:
        print("错误: 未找到 API Key")
        print("请在 OpenClaw WebUI 中配置:")
        print("  - primaryEnv: MINIMAX_API_KEY")
        print("  - 或配置 OPENAI_API_KEY / ANTHROPIC_API_KEY")
        sys.exit(1)
    
    print(f"✓ 检测到 {provider} API Key")
    
    # 设置环境变量（传递给子进程）
    env = os.environ.copy()
    env["MINIMAX_API_KEY"] = api_key
    
    # 确定 provider（优先使用参数）
    provider = args.provider or provider or "minimax"
    
    # 构建命令
    script_dir = Path(__file__).parent / "scripts"
    translate_script = script_dir / "translate_subtitle.py"
    
    cmd = [
        sys.executable, str(translate_script),
        args.input,
        "--provider", provider,
        "--batch-size", str(args.batch_size),
    ]
    
    if args.output:
        cmd.extend(["--output", args.output])
    
    if args.extract:
        cmd.append("--extract")
    
    if args.embed:
        cmd.append("--embed")
    
    # 执行翻译脚本
    print(f"执行命令: {' '.join(cmd)}")
    
    result = subprocess.run(
        cmd,
        env=env,
        cwd=str(script_dir),
    )
    
    sys.exit(result.returncode)


if __name__ == '__main__':
    main()
