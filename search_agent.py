"""
Dental Literature Search & Analysis Agent
===========================================

Uses PubMed E-utilities to search for the latest dental literature,
then calls SiliconFlow DeepSeek API to translate and summarize
abstracts into Traditional Chinese.
"""

import json
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional

import markdown
import requests

import config


# ─────────────────────────────────────────────────────────────────────────────
# Data Models
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class Article:
    pmid: str
    title: str
    abstract: str
    authors: list[str] = field(default_factory=list)
    journal: str = ""
    pub_date: str = ""
    doi: str = ""

    @property
    def is_valid(self) -> bool:
        """An article is considered valid if it has at least a title."""
        return bool(self.title.strip())

    @property
    def has_abstract(self) -> bool:
        return bool(self.abstract.strip())


@dataclass
class AnalysisResult:
    article: Article
    translated_abstract: str = ""
    core_finding: str = ""
    clinical_value: str = ""
    error: Optional[str] = None


# ─────────────────────────────────────────────────────────────────────────────
# PubMed API
# ─────────────────────────────────────────────────────────────────────────────


def search_pubmed(
    keyword: str,
    retmax: int = 10,
    sort: str = "date",
    mindate: Optional[str] = None,
    maxdate: Optional[str] = None,
) -> list[str]:
    """
    Search PubMed via E-utilities esearch.

    Parameters
    ----------
    keyword : str
        Search query (e.g. "dental implants")
    retmax : int
        Maximum number of results to return
    sort : str
        Sort order: "date" (most recent first), "relevance"
    mindate, maxdate : str or None
        Date range in format "YYYY/MM/DD"

    Returns
    -------
    List of PMID strings.
    """
    url = f"{config.PUBMED_BASE_URL}esearch.fcgi"
    params: dict = {
        "db": "pubmed",
        "term": keyword,
        "retmax": retmax,
        "retmode": "json",
        "sort": sort,
        "tool": config.PUBMED_TOOL,
        "email": config.PUBMED_EMAIL,
    }
    if mindate:
        params["mindate"] = mindate
        params["maxdate"] = maxdate or datetime.now().strftime("%Y/%m/%d")
        params["datetype"] = "pdat"

    resp = requests.get(url, params=params, timeout=30)
    resp.raise_for_status()
    data = resp.json()

    id_list = data.get("esearchresult", {}).get("idlist", [])
    total_count = data.get("esearchresult", {}).get("count", "0")
    print(f"  PubMed 搜尋完成：找到 {total_count} 篇文獻，取出前 {len(id_list)} 篇")
    return id_list


def fetch_article_details(pmids: list[str]) -> list[Article]:
    """
    Fetch full article details (title, abstract, authors, etc.) via efetch.

    NCBI rate limit: ~3 requests/second. We add a small delay between calls.
    """
    if not pmids:
        return []

    # Fetch in batches of 50 (NCBI chunk limit)
    batch_size = 50
    all_articles: list[Article] = []

    for i in range(0, len(pmids), batch_size):
        batch = pmids[i : i + batch_size]
        url = f"{config.PUBMED_BASE_URL}efetch.fcgi"
        params = {
            "db": "pubmed",
            "id": ",".join(batch),
            "retmode": "xml",
            "rettype": "abstract",
            "tool": config.PUBMED_TOOL,
            "email": config.PUBMED_EMAIL,
        }

        resp = requests.get(url, params=params, timeout=60)
        resp.raise_for_status()

        articles = _parse_pubmed_xml(resp.text)
        all_articles.extend(articles)

        # Be polite to NCBI servers
        if i + batch_size < len(pmids):
            time.sleep(0.5)

    return all_articles


def _parse_pubmed_xml(xml_text: str) -> list[Article]:
    """Parse PubMed XML response into Article dataclasses."""
    root = ET.fromstring(xml_text)
    articles: list[Article] = []

    for pubmed_article in root.findall(".//PubmedArticle"):
        try:
            medline = pubmed_article.find(".//MedlineCitation")
            if medline is None:
                continue

            pmid_elem = medline.find("PMID")
            pmid = pmid_elem.text if pmid_elem is not None else ""

            # ── Title ──
            title_elem = medline.find(".//ArticleTitle")
            title = _safe_text(title_elem)

            # ── Abstract ──
            abstract_parts = []
            for abs_elem in medline.findall(".//AbstractText"):
                label = abs_elem.get("Label", "")
                text = _safe_text(abs_elem)
                if label:
                    abstract_parts.append(f"{label}: {text}")
                else:
                    abstract_parts.append(text)
            abstract = "\n\n".join(abstract_parts)

            # ── Authors ──
            authors: list[str] = []
            for author in medline.findall(".//Author"):
                last = _safe_text(author.find("LastName"))
                fore = _safe_text(author.find("ForeName"))
                if last or fore:
                    authors.append(f"{last} {fore}".strip())
                else:
                    collective = _safe_text(author.find("CollectiveName"))
                    if collective:
                        authors.append(collective)

            # ── Journal ──
            journal_elem = medline.find(".//Journal/Title")
            journal = _safe_text(journal_elem)
            if not journal:
                journal = _safe_text(medline.find(".//Journal/ISOAbbreviation"))

            # ── Publication Date ──
            pub_date = _extract_pub_date(medline)

            # ── DOI ──
            doi = ""
            for eid in pubmed_article.findall(".//ArticleId"):
                if eid.get("IdType") == "doi":
                    doi = _safe_text(eid)
                    break

            article = Article(
                pmid=pmid,
                title=title,
                abstract=abstract,
                authors=authors,
                journal=journal,
                pub_date=pub_date,
                doi=doi,
            )
            if article.is_valid:
                articles.append(article)

        except Exception as exc:
            print(f"  [WARN] 解析一篇文獻時出錯: {exc}")
            continue

    return articles


def _safe_text(elem: Optional[ET.Element]) -> str:
    """Return element text or empty string, stripping extra whitespace."""
    if elem is None or elem.text is None:
        return ""
    return " ".join(elem.text.split())


def _extract_pub_date(medline: ET.Element) -> str:
    """Extract publication date from MedlineCitation XML."""
    parts: list[str] = []

    # Try PubDate first
    pub_date = medline.find(".//Journal/JournalIssue/PubDate")
    if pub_date is not None:
        for tag in ("Year", "Month", "Day"):
            elem = pub_date.find(tag)
            if elem is not None and elem.text:
                parts.append(elem.text.strip())

    # Fallback: try MedlineDate
    if not parts:
        medline_date = pub_date.find("MedlineDate") if pub_date is not None else None
        if medline_date is not None and medline_date.text:
            # Often contains something like "2025 Jan-Feb"
            match = re.search(r"(\d{4})", medline_date.text)
            if match:
                parts.append(match.group(1))

    return " ".join(parts) if parts else ""


# ─────────────────────────────────────────────────────────────────────────────
# SiliconFlow DeepSeek API
# ─────────────────────────────────────────────────────────────────────────────


def translate_and_summarize(abstract: str, title: str) -> dict:
    """
    Call SiliconFlow DeepSeek-R1 to translate and summarize an abstract.

    Returns a dict with keys:
      - translated_abstract
      - core_finding
      - clinical_value
    """
    if not abstract.strip():
        return {
            "translated_abstract": "（無摘要）",
            "core_finding": "（無摘要可供分析）",
            "clinical_value": "（無摘要可供分析）",
        }

    if not config.SILICONFLOW_API_KEY:
        print("  [WARNING] SILICONFLOW_API_KEY 未設定，跳過翻譯與分析")
        return {
            "translated_abstract": "（API Key 未設定）",
            "core_finding": "（API Key 未設定）",
            "clinical_value": "（API Key 未設定）",
        }

    headers = {
        "Authorization": f"Bearer {config.SILICONFLOW_API_KEY}",
        "Content-Type": "application/json",
    }

    user_message = f"""論文標題：{title}

摘要內容：
{abstract}
"""

    payload = {
        "model": config.SILICONFLOW_MODEL,
        "messages": [
            {"role": "system", "content": config.TRANSLATE_SYSTEM_PROMPT},
            {"role": "user", "content": user_message},
        ],
        "temperature": 0.3,
        "max_tokens": 4096,
    }

    try:
        resp = requests.post(
            f"{config.SILICONFLOW_BASE_URL}/chat/completions",
            headers=headers,
            json=payload,
            timeout=120,
        )
        resp.raise_for_status()
        data = resp.json()

        content = data["choices"][0]["message"]["content"]
        return _parse_llm_response(content)

    except requests.exceptions.Timeout:
        print("  [ERR] SiliconFlow API 請求超時 (120s)")
        return {
            "translated_abstract": "（API 請求超時）",
            "core_finding": "（API 請求超時）",
            "clinical_value": "（API 請求超時）",
        }
    except Exception as exc:
        print(f"  [ERR] SiliconFlow API 錯誤: {exc}")
        return {
            "translated_abstract": f"（API 錯誤: {exc}）",
            "core_finding": "",
            "clinical_value": "",
        }


def _parse_llm_response(content: str) -> dict:
    """
    Parse the structured LLM response into three sections.

    Expected format:
      ---
      ### 繁體中文翻譯
      ...
      ### 核心發現
      ...
      ### 臨床應用價值
      ...
    """
    result = {
        "translated_abstract": "",
        "core_finding": "",
        "clinical_value": "",
    }

    # Split by section headers
    section_pattern = re.compile(
        r"###\s*(繁體中文翻譯|核心發現|臨床應用價值)\s*\n?(.*?)(?=###|\Z)",
        re.DOTALL,
    )
    matches = section_pattern.findall(content)

    key_map = {
        "繁體中文翻譯": "translated_abstract",
        "核心發現": "core_finding",
        "臨床應用價值": "clinical_value",
    }

    for header, text in matches:
        key = key_map.get(header)
        if key:
            result[key] = text.strip()

    # Fallback: if parsing failed but we have content, treat the whole thing
    # as translated abstract and try to extract via heuristics
    if not any(result.values()) and content.strip():
        result["translated_abstract"] = content.strip()
        result["core_finding"] = "（無法自動解析，請參考上方翻譯）"
        result["clinical_value"] = "（無法自動解析）"

    return result


# ─────────────────────────────────────────────────────────────────────────────
# Markdown Output
# ─────────────────────────────────────────────────────────────────────────────


def save_report(
    results: list[AnalysisResult],
    keyword: str,
    output_dir: str = "reports",
) -> Path:
    """Save all analysis results as a single Markdown file."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_keyword = re.sub(r"[\\/:*?\"<>|]+", "_", keyword)[:40]
    filename = f"dental_digest_{safe_keyword}_{timestamp}.md"
    filepath = out_dir / filename

    lines: list[str] = []

    # ── Header ──
    lines.append(f"# 牙科文獻檢索報告：{keyword}")
    lines.append("")
    lines.append(f"- **檢索日期**：{datetime.now().strftime('%Y-%m-%d %H:%M')}")
    lines.append(f"- **文獻數量**：{len(results)} 篇")
    lines.append(f"- **資料來源**：PubMed (NCBI E-utilities)")
    lines.append(f"- **翻譯/分析模型**：{config.SILICONFLOW_MODEL}")
    lines.append("")
    lines.append("---")
    lines.append("")

    # ── Summary Table ──
    lines.append("## 文獻一覽")
    lines.append("")
    lines.append("| # | 標題 | 期刊 | 日期 | 作者 |")
    lines.append("|---|------|------|------|------|")
    for idx, result in enumerate(results, 1):
        a = result.article
        title_short = a.title[:60] + "..." if len(a.title) > 60 else a.title
        authors_short = ", ".join(a.authors[:2])
        if len(a.authors) > 2:
            authors_short += " et al."
        lines.append(
            f"| {idx} | {title_short} | {a.journal[:30]} | {a.pub_date} | {authors_short} |"
        )
    lines.append("")

    # ── Detailed Analysis ──
    lines.append("---")
    lines.append("")
    lines.append("## 詳細分析")
    lines.append("")

    for idx, result in enumerate(results, 1):
        a = result.article

        lines.append(f"### {idx}. {a.title}")
        lines.append("")

        # Metadata
        lines.append("| 欄位 | 內容 |")
        lines.append("|------|------|")
        lines.append(f"| **PubMed ID** | [{a.pmid}](https://pubmed.ncbi.nlm.nih.gov/{a.pmid}/) |")
        lines.append(f"| **期刊** | {a.journal} |")
        lines.append(f"| **發表日期** | {a.pub_date} |")
        lines.append(f"| **作者** | {', '.join(a.authors) if a.authors else 'N/A'} |")
        if a.doi:
            lines.append(f"| **DOI** | {a.doi} |")
        lines.append("")

        # Error?
        if result.error:
            lines.append(f"> ⚠ **錯誤**：{result.error}")
            lines.append("")
            continue

        # Original Abstract (English)
        lines.append("#### 原始摘要 (英文)")
        lines.append("")
        if a.has_abstract:
            lines.append("> " + "\n> ".join(a.abstract.split("\n")))
        else:
            lines.append("*（無摘要）*")
        lines.append("")

        # Translated Abstract
        lines.append("#### 繁體中文翻譯")
        lines.append("")
        lines.append(result.translated_abstract)
        lines.append("")

        # Core Finding
        lines.append("#### 核心發現")
        lines.append("")
        lines.append(result.core_finding)
        lines.append("")

        # Clinical Value
        lines.append("#### 臨床應用價值")
        lines.append("")
        lines.append(result.clinical_value)
        lines.append("")

        lines.append("---")
        lines.append("")

    # ── Footer ──
    lines.append(
        "*報告由 Dental Search Agent 自動產生，翻譯內容由 AI 生成，僅供參考。*"
    )

    filepath.write_text("\n".join(lines), encoding="utf-8")
    return filepath


# ─────────────────────────────────────────────────────────────────────────────
# PDF Output
# ─────────────────────────────────────────────────────────────────────────────


def generate_pdf(md_path: Path) -> Path:
    """
    Convert the Markdown report to a PDF using reportlab.
    Supports Chinese via Windows SimSun font.
    """
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.lib.enums import TA_CENTER
    from reportlab.platypus import (
        SimpleDocTemplate, Paragraph, Spacer,
        Table, TableStyle, HRFlowable,
    )
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    pdf_path = md_path.with_suffix(".pdf")
    md_content = md_path.read_text(encoding="utf-8")

    # Register Chinese font
    FONT_PATH = "C:/Windows/Fonts/simsun.ttc"
    pdfmetrics.registerFont(TTFont("SimSun", FONT_PATH))

    # Build document
    doc = SimpleDocTemplate(
        str(pdf_path), pagesize=A4,
        topMargin=25*mm, bottomMargin=25*mm,
        leftMargin=20*mm, rightMargin=20*mm,
    )

    # Styles
    title_style = ParagraphStyle("T", fontName="SimSun", fontSize=18, leading=24,
                                  textColor=(0.102, 0.322, 0.463), spaceAfter=6)
    h1_style = ParagraphStyle("H1", fontName="SimSun", fontSize=16, leading=22,
                               textColor=(0.102, 0.322, 0.463), spaceBefore=16, spaceAfter=6)
    h2_style = ParagraphStyle("H2", fontName="SimSun", fontSize=14, leading=19,
                               textColor=(0.173, 0.498, 0.722), spaceBefore=12, spaceAfter=4)
    h3_style = ParagraphStyle("H3", fontName="SimSun", fontSize=12, leading=16,
                               textColor=(0.173, 0.498, 0.722), spaceBefore=10, spaceAfter=3)
    h4_style = ParagraphStyle("H4", fontName="SimSun", fontSize=11, leading=15,
                               textColor=(0.2, 0.2, 0.2), spaceBefore=8, spaceAfter=2)
    normal_style = ParagraphStyle("N", fontName="SimSun", fontSize=10.5, leading=16,
                                   spaceBefore=1, spaceAfter=3)
    quote_style = ParagraphStyle("Q", fontName="SimSun", fontSize=9.5, leading=14,
                                  leftIndent=12, textColor=(0.4, 0.4, 0.4),
                                  spaceBefore=2, spaceAfter=2)
    list_style = ParagraphStyle("L", fontName="SimSun", fontSize=10.5, leading=16,
                                 leftIndent=8, spaceBefore=1, spaceAfter=1)
    cell_style = ParagraphStyle("C", fontName="SimSun", fontSize=9, leading=13)
    footer_style = ParagraphStyle("F", fontName="SimSun", fontSize=9, leading=13,
                                   alignment=TA_CENTER, textColor=(0.6, 0.6, 0.6))

    def esc(t):
        return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    story = []
    lines = md_content.split("\n")
    i = 0
    in_table = False
    table_data = []
    table_cols = 0

    def flush_table():
        nonlocal table_data, table_cols, in_table
        if not table_data:
            return
        header = table_data[0]
        body = table_data[1:] if len(table_data) > 1 else []
        ts = TableStyle([
            ("FONTNAME", (0, 0), (-1, 0), "SimSun"),
            ("FONTNAME", (0, 1), (-1, -1), "SimSun"),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("BACKGROUND", (0, 0), (-1, 0), (0.918, 0.949, 0.973)),
            ("TEXTCOLOR", (0, 0), (-1, 0), (0.102, 0.322, 0.463)),
            ("GRID", (0, 0), (-1, -1), 0.5, (0.733, 0.733, 0.733)),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ])
        def cp(t):
            return Paragraph(esc(t) if t else "", cell_style)
        wrapped = [cp(c) for c in header]
        rows = [[cp(c) for c in row] for row in body]
        tbl = Table([wrapped] + rows, colWidths=[doc.width / table_cols] * table_cols)
        tbl.setStyle(ts)
        story.append(tbl)
        story.append(Spacer(1, 6))
        table_data = []
        table_cols = 0
        in_table = False

    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()

        # Separator
        if re.match(r"^[-=*]{3,}$", stripped) and not in_table:
            story.append(Spacer(1, 6))
            story.append(HRFlowable(
                width="100%", thickness=0.5,
                color=(0.8, 0.8, 0.8), spaceAfter=6))
            i += 1
            continue

        # Table row
        if stripped.startswith("|") and stripped.endswith("|"):
            cells = [c.strip() for c in stripped.split("|") if c.strip()]
            if cells:
                is_sep = all(c.replace("-", "").strip() == "" for c in cells)
                if not is_sep:
                    table_data.append(cells)
                    table_cols = max(table_cols, len(cells))
                    in_table = True
            i += 1
            continue

        # End of table
        if in_table:
            flush_table()
            continue

        # Empty line
        if not stripped:
            story.append(Spacer(1, 4))
            i += 1
            continue

        # Headers
        if stripped.startswith("# "):
            story.append(Paragraph(esc(stripped[2:]), title_style))
        elif stripped.startswith("## "):
            story.append(Paragraph(esc(stripped[3:]), h1_style))
        elif stripped.startswith("### "):
            story.append(Paragraph(esc(stripped[4:]), h2_style))
        elif stripped.startswith("#### "):
            story.append(Paragraph(esc(stripped[5:]), h3_style))
        # Blockquote
        elif stripped.startswith("> "):
            story.append(Paragraph(esc(stripped[2:]), quote_style))
        # Bullet list
        elif stripped.startswith("- "):
            story.append(Paragraph("&bull; " + esc(stripped[2:]), list_style))
        # Numbered list
        elif re.match(r"^\d+\.\s", stripped):
            story.append(Paragraph(esc(stripped), list_style))
        # Normal paragraph
        else:
            story.append(Paragraph(esc(stripped), normal_style))

        i += 1

    if in_table:
        flush_table()

    doc.build(story)
    return pdf_path


# ─────────────────────────────────────────────────────────────────────────────
# Main Entry Point
# ─────────────────────────────────────────────────────────────────────────────
# Main Entry Point
# ─────────────────────────────────────────────────────────────────────────────


def main():
    import argparse

    parser = argparse.ArgumentParser(
        description="Dental Literature Search & Analysis Agent",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "範例：\n"
            "  python search_agent.py --keyword 'dental implants' --count 10\n"
            "  python search_agent.py --keyword 'peri-implantitis' --count 5 --sort relevance\n"
        ),
    )
    parser.add_argument(
        "--keyword",
        type=str,
        default="dental implants",
        help="PubMed 搜尋關鍵字 (預設: dental implants)",
    )
    parser.add_argument(
        "--count",
        type=int,
        default=5,
        help="擷取文獻數量 (預設: 5)",
    )
    parser.add_argument(
        "--sort",
        type=str,
        default="date",
        choices=["date", "relevance"],
        help="排序方式: date (最新) 或 relevance (最相關) (預設: date)",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default="reports",
        help="報告輸出目錄 (預設: reports)",
    )
    parser.add_argument(
        "--mindate",
        type=str,
        default=None,
        help="起始日期 (YYYY/MM/DD)，例如 2024/01/01",
    )
    parser.add_argument(
        "--maxdate",
        type=str,
        default=None,
        help="結束日期 (YYYY/MM/DD)，例如 2025/12/31",
    )

    args = parser.parse_args()

    print("=" * 60)
    print("  [Dental] 牙科文獻檢索與分析工具")
    print(f"  關鍵字: {args.keyword}")
    print(f"  數量:   {args.count}")
    print("=" * 60)
    print()

    # ── Step 1: Search PubMed ──
    print("[Step 1/4] 搜尋 PubMed...")
    pmids = search_pubmed(
        keyword=args.keyword,
        retmax=args.count,
        sort=args.sort,
        mindate=args.mindate,
        maxdate=args.maxdate,
    )

    if not pmids:
        print("!! 未找到任何文獻，請嘗試不同的關鍵字。")
        return

    print()

    # ── Step 2: Fetch Details ──
    print("[Step 2/4] 擷取文獻詳細資訊...")
    articles = fetch_article_details(pmids)
    print(f"  成功擷取 {len(articles)} 篇文獻資料")

    if not articles:
        print("!! 無法擷取文獻資料。")
        return

    print()

    # ── Step 3: Translate & Summarize ──
    print("[Step 3/4] 呼叫 SiliconFlow DeepSeek 進行翻譯與分析...")
    results: list[AnalysisResult] = []

    for i, article in enumerate(articles, 1):
        print(f"  [{i}/{len(articles)}] " + article.title[:70] + "...")

        if not article.has_abstract:
            print("    -> 無摘要，跳過翻譯")
            results.append(
                AnalysisResult(
                    article=article,
                    translated_abstract="（該文獻無摘要）",
                    core_finding="（無摘要可供分析）",
                    clinical_value="（無摘要可供分析）",
                )
            )
            continue

        analysis = translate_and_summarize(article.abstract, article.title)
        results.append(AnalysisResult(article=article, **analysis))

        # Small delay to avoid hitting rate limits
        if i < len(articles):
            time.sleep(1)

    print()

    # ── Step 4: Save Report ──
    print("[Step 4/4] 儲存報告...")
    report_path = save_report(results, keyword=args.keyword, output_dir=args.output_dir)

    # ── Step 5: Generate PDF ──
    print("[Step 5/5] 生成 PDF...")
    pdf_path = None
    try:
        pdf_path = generate_pdf(report_path)
        print(f"  PDF 已儲存至：{pdf_path.resolve()}")
    except Exception as exc:
        print(f"  [WARN] PDF 生成失敗: {exc}")
        print("  仍可使用 Markdown 報告。")

    print()
    print("=" * 60)
    print(f"  [OK] 完成！報告已儲存至：")
    print(f"     Markdown: {report_path.resolve()}")
    if pdf_path:
        print(f"     PDF:      {pdf_path.resolve()}")
    print("=" * 60)


if __name__ == "__main__":
    main()
