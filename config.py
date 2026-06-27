"""
Configuration file for PubMed and SiliconFlow DeepSeek API.

Edit the values below or set environment variables:
  - SILICONFLOW_API_KEY
  - PUBMED_EMAIL (optional, recommended by NCBI)
"""

import os
from dotenv import load_dotenv

# ── Load .env file (if present) ─────────────────────────────────────────
load_dotenv()

# ── PubMed E-utilities API ──────────────────────────────────────────────
PUBMED_BASE_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
PUBMED_EMAIL = os.getenv("PUBMED_EMAIL", "your_email@example.com")
PUBMED_TOOL = "DentalSearchAgent"

# ── SiliconFlow DeepSeek API ────────────────────────────────────────────
SILICONFLOW_API_KEY = os.getenv("SILICONFLOW_API_KEY", "")
SILICONFLOW_BASE_URL = "https://api.siliconflow.cn/v1"
SILICONFLOW_MODEL = "deepseek-ai/DeepSeek-R1"

# The default prompt for translating and summarizing an abstract
TRANSLATE_SYSTEM_PROMPT = (
    "你是一个牙科医学文献分析助手。请将以下英文论文摘要翻译成繁体中文，"
    "然后从两个角度进行总结：\n"
    "1. **核心发现**：该研究的主要发现和结论\n"
    "2. **临床应用价值**：该研究结果对临床牙科实践的潜在影响\n\n"
    "请使用以下格式：\n"
    "---\n"
    "### 繁體中文翻譯\n"
    "[翻譯內容]\n\n"
    "### 核心發現\n"
    "[核心發現]\n\n"
    "### 臨床應用價值\n"
    "[臨床應用價值]\n"
)