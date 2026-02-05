#!/bin/bash
# extract_subtitle.sh - 从视频中提取英文字幕
# 用法: ./extract_subtitle.sh <视频文件> [--format srt|ass]

set -e

# 颜色输出
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# 默认配置
FORMAT="srt"
LANGUAGE="eng"

# 解析参数
if [ $# -lt 1 ]; then
    echo "用法: $0 <视频文件> [--format srt|ass]"
    echo "  示例: $0 video.mkv"
    echo "  示例: $0 video.mkv --format ass"
    exit 1
fi

INPUT_FILE="$1"
shift

while [[ $# -gt 0 ]]; do
    case $1 in
        --format)
            FORMAT="$2"
            shift 2
            ;;
        --lang)
            LANGUAGE="$2"
            shift 2
            ;;
        *)
            echo "未知参数: $1"
            exit 1
            ;;
    esac
done

# 检查输入文件
if [ ! -f "$INPUT_FILE" ]; then
    echo -e "${RED}错误: 文件不存在: $INPUT_FILE${NC}"
    exit 1
fi

# 检查 ffmpeg
if ! command -v ffmpeg &> /dev/null; then
    echo -e "${RED}错误: ffmpeg 未安装${NC}"
    exit 1
fi

# 获取文件名（不含扩展名）
BASENAME="${INPUT_FILE%.*}"
EXTENSION="${INPUT_FILE##*.}"

# 输出文件名
OUTPUT_FILE="${BASENAME}.${LANGUAGE}.${FORMAT}"

echo "=========================================="
echo "视频字幕提取工具"
echo "=========================================="
echo "输入文件: $INPUT_FILE"
echo "输出格式: $FORMAT"
echo "字幕语言: $LANGUAGE"
echo "输出文件: $OUTPUT_FILE"
echo "=========================================="

# 检查字幕流
echo "检查视频中的字幕流..."
SUBTITLE_INFO=$(ffprobe -v error -select_streams s -show_entries stream=index,codec_name,language -of csv=p=0 "$INPUT_FILE" 2>/dev/null || echo "")

if [ -z "$SUBTITLE_INFO" ]; then
    echo -e "${YELLOW}警告: 未检测到字幕流${NC}"
    echo "尝试从视频流中提取文本..."
    
    # 方案1: 尝试使用 ffmpeg 直接提取
    if [ "$FORMAT" = "srt" ]; then
        ffmpeg -i "$INPUT_FILE" -map 0:s:0 -c:s copy "${BASENAME}.${LANGUAGE}.srt" -y 2>/dev/null || true
        
        if [ -f "${BASENAME}.${LANGUAGE}.srt" ] && [ -s "${BASENAME}.${LANGUAGE}.srt" ]; then
            echo -e "${GREEN}✓ 字幕提取成功: ${BASENAME}.${LANGUAGE}.srt${NC}"
            exit 0
        fi
    fi
    
    echo -e "${RED}错误: 无法从视频中提取字幕${NC}"
    echo "可能原因:"
    echo "  1. 视频中没有内嵌字幕流"
    echo "  2. 字幕被加密（BD/DVD）"
    echo "  3. 需要使用外部字幕文件"
    exit 1
fi

echo "检测到字幕流:"
echo "$SUBTITLE_INFO"

# 查找英文字幕流索引
STREAM_INDEX=""
for line in $SUBTITLE_INFO; do
    INDEX=$(echo "$line" | cut -d',' -f1)
    LANG=$(echo "$line" | cut -d',' -f3)
    if [ "$LANG" = "$LANGUAGE" ] || [ "$LANG" = "eng" ] || [ "$LANG" = "en" ]; then
        STREAM_INDEX="$INDEX"
        break
    fi
done

if [ -z "$STREAM_INDEX" ]; then
    echo -e "${YELLOW}未找到英文字幕，使用第一个字幕流${NC}"
    STREAM_INDEX=$(echo "$SUBTITLE_INFO" | head -n1 | cut -d',' -f1)
fi

echo "使用字幕流: $STREAM_INDEX"

# 提取字幕
echo "正在提取字幕..."

if [ "$FORMAT" = "ass" ]; then
    # 提取为 ASS 格式（保留样式）
    ffmpeg -i "$INPUT_FILE" \
        -map 0:s:$STREAM_INDEX \
        -c:s ass \
        "$OUTPUT_FILE" \
        -y 2>/dev/null
    
    if [ $? -eq 0 ] && [ -f "$OUTPUT_FILE" ]; then
        echo -e "${GREEN}✓ ASS 字幕提取成功: $OUTPUT_FILE${NC}"
    else
        echo -e "${RED}✗ ASS 字幕提取失败${NC}"
        exit 1
    fi
else
    # 提取为 SRT 格式（通用格式）
    # 尝试直接复制
    ffmpeg -i "$INPUT_FILE" \
        -map 0:s:$STREAM_INDEX \
        -c:s srt \
        "${BASENAME}.${LANGUAGE}.tmp.srt" \
        -y 2>/dev/null
    
    if [ $? -eq 0 ] && [ -f "${BASENAME}.${LANGUAGE}.tmp.srt" ] && [ -s "${BASENAME}.${LANGUAGE}.tmp.srt" ]; then
        # 如果是 ASS 格式，转换为 SRT
        if [ "${EXTENSION}" = "ass" ]; then
            ffmpeg -i "${BASENAME}.${LANGUAGE}.tmp.srt" \
                -c:s srt \
                "$OUTPUT_FILE" \
                -y 2>/dev/null
            rm -f "${BASENAME}.${LANGUAGE}.tmp.srt"
        else
            mv "${BASENAME}.${LANGUAGE}.tmp.srt" "$OUTPUT_FILE"
        fi
        echo -e "${GREEN}✓ SRT 字幕提取成功: $OUTPUT_FILE${NC}"
    else
        # 备选方案: 使用 format=fire字幕
        ffmpeg -i "$INPUT_FILE" \
            -map 0:s:$STREAM_index \
            -c:s copy \
            "${BASENAME}.${LANGUAGE}.${FORMAT}" \
            -y 2>/dev/null
        
        if [ $? -eq 0 ]; then
            echo -e "${GREEN}✓ 字幕流复制成功: ${BASENAME}.${LANGUAGE}.${FORMAT}${NC}"
        else
            echo -e "${RED}✗ 字幕提取失败${NC}"
            exit 1
        fi
    fi
fi

# 显示字幕文件信息
if [ -f "$OUTPUT_FILE" ]; then
    echo ""
    echo "字幕文件信息:"
    LINES=$(wc -l < "$OUTPUT_FILE")
    echo "  - 文件路径: $OUTPUT_FILE"
    echo "  - 行数: $LINES"
    echo "  - 大小: $(du -h "$OUTPUT_FILE" | cut -f1)"
fi

echo ""
echo "=========================================="
echo -e "${GREEN}字幕提取完成！${NC}"
echo "=========================================="
echo "下一步: 使用 translate_subtitle.py 翻译字幕"
echo "  ./scripts/translate_subtitle.py $OUTPUT_FILE"
echo "=========================================="
