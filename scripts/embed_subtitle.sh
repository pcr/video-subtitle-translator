#!/bin/bash
# embed_subtitle.sh - 将字幕封装到视频中
# 用法: ./embed_subtitle.sh <源视频> <字幕文件> [输出视频]

set -e

# 颜色输出
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# 解析参数
if [ $# -lt 2 ]; then
    echo "用法: $0 <源视频> <字幕文件> [输出视频]"
    echo "  示例: $0 video.mp4 subtitle.srt output.mp4"
    echo "  示例: $0 video.mkv subtitle.ass"
    exit 1
fi

INPUT_VIDEO="$1"
SUBTITLE_FILE="$2"
OUTPUT_VIDEO="${3:-}"

# 检查输入文件
if [ ! -f "$INPUT_VIDEO" ]; then
    echo -e "${RED}错误: 视频文件不存在: $INPUT_VIDEO${NC}"
    exit 1
fi

if [ ! -f "$SUBTITLE_FILE" ]; then
    echo -e "${RED}错误: 字幕文件不存在: $SUBTITLE_FILE${NC}"
    exit 1
fi

# 检查 ffmpeg
if ! command -v ffmpeg &> /dev/null; then
    echo -e "${RED}错误: ffmpeg 未安装${NC}"
    exit 1
fi

# 获取文件名
BASENAME="${INPUT_VIDEO%.*}"
EXTENSION="${INPUT_VIDEO##*.}"

# 确定输出文件名
if [ -z "$OUTPUT_VIDEO" ]; then
    OUTPUT_VIDEO="${BASENAME}_subtitled.${EXTENSION}"
fi

echo "=========================================="
echo "视频字幕封装工具"
echo "=========================================="
echo "源视频: $INPUT_VIDEO"
echo "字幕文件: $SUBTITLE_FILE"
echo "输出视频: $OUTPUT_VIDEO"
echo "=========================================="

# 检测字幕格式
SUBTITLE_EXT="${SUBTITLE_FILE##*.}"
SUBTITLE_EXT=$(echo "$SUBTITLE_EXT" | tr '[:upper:]' '[:lower:]')

if [ "$SUBTITLE_EXT" = "ass" ]; then
    FORMAT_FLAG="ass"
    SUBTITLE_CODEC="ass"
else
    FORMAT_FLAG="srt"
    SUBTITLE_CODEC="srt"
fi

# 获取字幕语言
SUBTITLE_LANG="chi"
if [ "$SUBTITLE_EXT" = "srt" ]; then
    # 检查文件名中是否包含语言标识
    if [[ "$SUBTITLE_FILE" == *".zh."* ]]; then
        SUBTITLE_LANG="chi"
    elif [[ "$SUBTITLE_FILE" == *".en."* ]]; then
        SUBTITLE_LANG="eng"
    fi
fi

echo "字幕格式: $FORMAT_FLAG"
echo "字幕语言: $SUBTITLE_LANG"
echo "开始封装..."

# 封装字幕
# 方案1: 直接复制字幕流（推荐，保持原质量）
if ffmpeg -i "$INPUT_VIDEO" 2>&1 | grep -q "Stream.*Subtitle"; then
    echo "检测到视频中已有字幕流..."
    
    # 复制视频和音频流，添加中文字幕流
    ffmpeg -i "$INPUT_VIDEO" \
        -i "$SUBTITLE_FILE" \
        -map 0:v -map 0:a -map 1:0 \
        -c:v copy \
        -c:a copy \
        -c:s "${SUBTITLE_CODEC}" \
        -metadata:s:s:0 language="${SUBTITLE_LANG}" \
        "$OUTPUT_VIDEO" \
        -y 2>&1 | grep -E "(Stream|Stream.*copy|Video|Audio|Subtitle|error|warning|Output)" || true
    
    if [ $? -eq 0 ] && [ -f "$OUTPUT_VIDEO" ]; then
        echo -e "${GREEN}✓ 字幕封装成功（复制流模式）${NC}"
    else
        echo -e "${YELLOW}复制流模式失败，尝试重新编码...${NC}"
        USE_REENCODE=1
    fi
else
    USE_REENCODE=1
fi

# 方案2: 重新编码视频并烧录字幕
if [ "${USE_REENCODE:-0}" = "1" ]; then
    echo "重新编码视频并烧录字幕..."
    
    # 检查系统字体（用于 ASS 字幕渲染）
    if [ "$SUBTITLE_EXT" = "ass" ]; then
        FONT_DIR=""
        for dir in /System/Library/Fonts /Library/Fonts ~/Library/Fonts; do
            if [ -d "$dir" ]; then
                FONT_DIR="$dir"
                break
            fi
        done
        
        if [ -z "$FONT_DIR" ]; then
            echo -e "${YELLOW}警告: 未找到字体目录，ASS 字幕样式可能不正确${NC}"
        fi
    fi
    
    # 提取字幕流信息
    SUBTITLE_START="0"
    
    # 构建 ffmpeg 命令
    if [ "$SUBTITLE_EXT" = "ass" ]; then
        # ASS 字幕_filter 烧 - 使用 complex录
        ffmpeg -i "$INPUT_VIDEO" \
            -vf "ass=$SUBTITLE_FILE" \
            -c:v libx264 \
            -preset medium \
            -crf 20 \
            -c:a copy \
            "$OUTPUT_VIDEO" \
            -y 2>&1 | grep -E "(Stream|Video|Audio|error|warning|Output|frame|fps)" || true
    else
        # SRT 字幕 - 使用 subtitles 滤镜
        ffmpeg -i "$INPUT_VIDEO" \
            -vf "subtitles=$SUBTITLE_FILE" \
            -c:v libx264 \
            -preset medium \
            -crf 20 \
            -c:a copy \
            "$OUTPUT_VIDEO" \
            -y 2>&1 | grep -E "(Stream|Video|Audio|error|warning|Output|frame|fps)" || true
    fi
    
    if [ $? -eq 0 ] && [ -f "$OUTPUT_VIDEO" ]; then
        echo -e "${GREEN}✓ 字幕封装成功（烧录模式）${NC}"
    else
        echo -e "${RED}✗ 字幕封装失败${NC}"
        exit 1
    fi
fi

# 显示输出文件信息
if [ -f "$OUTPUT_VIDEO" ]; then
    echo ""
    echo "输出文件信息:"
    echo "  - 文件路径: $OUTPUT_VIDEO"
    echo "  - 大小: $(du -h "$OUTPUT_VIDEO" | cut -f1)"
    echo "  - 原视频大小: $(du -h "$INPUT_VIDEO" | cut -f1)"
    
    # 检查字幕流
    echo ""
    echo "字幕流检查:"
    ffprobe "$OUTPUT_VIDEO" 2>&1 | grep -i "Stream.*Subtitle" || echo "  未能检测到字幕流"
fi

echo ""
echo "=========================================="
echo -e "${GREEN}字幕封装完成！${NC}"
echo "=========================================="
echo "输出文件: $OUTPUT_VIDEO"
echo "=========================================="
