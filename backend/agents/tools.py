"""
Tool Calling 工具池 — 供 ReAct Agent 自主调用
Author: ch

工具列表:
  - generate_voice: TTS 语音合成
  - generate_pdf: 生成 PDF 文档
  - generate_word: 生成 Word 文档
  - search_web: 搜索互联网获取实时信息
  - generate_image: AI 生图（占位，后续接入千问 API）
  - get_current_datetime: 获取当前时间
"""

import re
import uuid
import logging
from pathlib import Path
from datetime import datetime

from langchain_core.tools import tool

logger = logging.getLogger(__name__)

DOC_DIR = Path("data/documents")


# ── 语音合成 ──────────────────────────────────────────────

@tool
async def generate_voice(text: str) -> str:
    """将文字转为语音。当用户要求"念给我听"、"出声"、"语音回复"、"读给我听"等时调用。

    Args:
        text: 要转换为语音的文字内容
    """
    try:
        from backend.services.tts_service import text_to_speech
        clean = re.sub(r"[（(][^)）]*[)）]", "", text).strip()
        if not clean:
            return "没有可转换的文本。"
        filename = await text_to_speech(clean)
        logger.info("语音工具 | file=%s", filename)
        return f"语音已生成: /audio/{filename}"
    except Exception as e:
        logger.error("语音工具失败: %s", e)
        return f"语音生成失败: {e}"


# ── PDF 生成 ──────────────────────────────────────────────

@tool
async def generate_pdf(title: str, content: str) -> str:
    """生成 PDF 文档并返回下载链接。当用户要求导出 PDF、保存为文件时调用。

    Args:
        title: 文档标题
        content: 文档正文内容
    """
    try:
        from fpdf import FPDF

        DOC_DIR.mkdir(parents=True, exist_ok=True)
        filename = f"{uuid.uuid4().hex[:10]}.pdf"
        filepath = DOC_DIR / filename

        pdf = FPDF()
        pdf.add_page()

        # 加载中文字体（使用系统字体）
        font_paths = [
            "C:/Windows/Fonts/msyh.ttc",      # 微软雅黑
            "C:/Windows/Fonts/simsun.ttc",     # 宋体
            "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",  # Linux
        ]
        font_loaded = False
        for fp in font_paths:
            if Path(fp).exists():
                pdf.add_font("zh", "", fp, uni=True)
                pdf.set_font("zh", size=16)
                font_loaded = True
                break

        if not font_loaded:
            pdf.set_font("Helvetica", size=16)

        # 标题
        pdf.cell(0, 15, title, ln=True, align="C")
        pdf.ln(5)

        # 正文
        if font_loaded:
            pdf.set_font("zh", size=11)
        else:
            pdf.set_font("Helvetica", size=11)
        pdf.multi_cell(0, 8, content)

        pdf.output(str(filepath))
        logger.info("PDF 生成 | file=%s | title=%s", filename, title)
        return f"PDF 已生成: /documents/{filename}"
    except Exception as e:
        logger.error("PDF 生成失败: %s", e)
        return f"PDF 生成失败: {e}"


# ── Word 生成 ─────────────────────────────────────────────

@tool
async def generate_word(title: str, content: str) -> str:
    """生成 Word 文档并返回下载链接。当用户要求导出 Word、写文档时调用。

    Args:
        title: 文档标题
        content: 文档正文内容
    """
    try:
        from docx import Document

        DOC_DIR.mkdir(parents=True, exist_ok=True)
        filename = f"{uuid.uuid4().hex[:10]}.docx"
        filepath = DOC_DIR / filename

        doc = Document()
        doc.add_heading(title, level=1)
        for paragraph in content.split("\n"):
            paragraph = paragraph.strip()
            if paragraph:
                doc.add_paragraph(paragraph)

        doc.save(str(filepath))
        logger.info("Word 生成 | file=%s | title=%s", filename, title)
        return f"Word 已生成: /documents/{filename}"
    except Exception as e:
        logger.error("Word 生成失败: %s", e)
        return f"Word 生成失败: {e}"


# ── 网页搜索 ──────────────────────────────────────────────

@tool
async def search_web(query: str) -> str:
    """搜索互联网获取最新信息。当用户询问实时新闻、最新事件、网上能查到的信息时调用。

    Args:
        query: 搜索关键词
    """
    try:
        import httpx
        import trafilatura

        # 使用 DuckDuckGo 搜索（免费，无需 API Key）
        search_url = f"https://html.duckduckgo.com/html/?q={query}"
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
            resp = await client.get(search_url, headers=headers)
            resp.raise_for_status()

        # 用 trafilatura 从搜索结果页提取链接和摘要
        results = trafilatura.extract(resp.text, include_links=True, output_format="txt")

        if not results:
            return f"搜索 '{query}' 未找到相关结果。"

        # 截断到 2000 字
        if len(results) > 2000:
            results = results[:2000] + "\n...(内容已截断)"

        logger.info("网页搜索 | query=%s | len=%d", query, len(results))
        return f"搜索结果:\n{results}"
    except Exception as e:
        logger.error("网页搜索失败: %s", e)
        return f"网页搜索失败: {e}"


# ── AI 生图 ───────────────────────────────────────────────

@tool
async def generate_image(prompt: str) -> str:
    """根据描述生成图片。当用户要求画图、生成图片、画一张...时调用。

    Args:
        prompt: 图片描述（英文效果更好）
    """
    # TODO: 接入千问/阿里云图片生成 API
    logger.info("生图工具（占位）| prompt=%s", prompt)
    return "图片生成功能正在开发中，敬请期待！你可以先让我用文字描述这幅画面。"


# ── 当前时间 ──────────────────────────────────────────────

@tool
def get_current_datetime() -> str:
    """获取当前的日期、时间和星期几。当用户问"今天几号"、"现在几点"、"星期几"等时间相关问题时调用。"""
    now = datetime.now()
    weekdays = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
    return now.strftime(f"%Y年%m月%d日 %H:%M:%S {weekdays[now.weekday()]}")


# ── 工具列表 & 映射 ──────────────────────────────────────

TOOLS = [generate_voice, generate_pdf, generate_word, search_web, generate_image, get_current_datetime]

TOOL_MAP = {t.name: t for t in TOOLS}
