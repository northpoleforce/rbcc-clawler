import csv
import re
import time
from pathlib import Path
from typing import List

CSV_DIR = Path(__file__).parent / 'csv'
RAW_PATTERN = re.compile(r'^ns_bids_(\d+)_raw\.csv$')
OUTPUT_SUFFIX = 'clean'
INCLUDE_LENGTH_FIELD = False  # 不需要长度列

# ================== 可配置噪声与截断 ================== #
NAV_PATTERNS: List[str] = [
    '明珠湾区 | English | 简体版 | 繁体版 | 无障碍浏览 | 长者助手 | 登录',
    '欢迎您光临南沙区政府！ 欢迎您光临南沙区政府！',
    # 新增要删除的整段（用户追加）
    '建设项目批准实施 政府权责清单 招投标信息 南沙数据 公共服务事项清单 投资环境 投资动态 投资政策 投资指南 招投标信息'
]

NAV_REGEX_PATTERNS: List[str] = [
    r"明珠湾区\s*\|\s*English[\s\S]{0,800}?工作机构",
    r"您现在的位置：[\s\S]{0,300}?招投标信息",
    r"明珠湾区[\s\S]{0,800}?欢迎您光临南沙区政府！"
]

CUT_KEYWORDS = [
    '分享到： 联系我们',
    '分享到：联系我们',
    '分享到:'
]

CONTENT_HINTS = [
    '项目', '公告', '招标', '采购', '结果'
]

# 需要整体清除的单词/词块（出现即删除，不区分顺序）
EXTRA_REMOVE_TOKENS = [
    '建设项目批准实施', '政府权责清单', '招投标信息', '南沙数据', '公共服务事项清单',
    '投资环境', '投资动态', '投资政策', '投资指南'
]

# 新增：来源 + 发布日期 + 浏览字号 前缀块裁剪（含其之前内容全部去掉）。
# 示例：来源：广州市南沙区市场监督管理局 发布日期：2025-08-15 【浏览字号 : 大 中 小 】 -
SOURCE_BLOCK_REGEX = re.compile(
    r'来源：.*?发布日期：20\d{2}-\d{2}-\d{2}\s*[【\[]?浏览字号\s*[:：].{0,40}?[】\]]?'
)
# 新增：匹配精确的浏览字号标记，出现时保留其后内容，删除其之前所有文本
BROWSER_MARKER_REGEX = re.compile(r'【\s*浏览字号\s*[:：]\s*大\s*中\s*小\s*】')

# ================== 基础工具函数 ================== #

def find_latest_raw_file():
    latest_ts = -1
    latest_file = None
    if not CSV_DIR.exists():
        raise FileNotFoundError(f'目录不存在: {CSV_DIR}')
    for f in CSV_DIR.iterdir():
        if not f.is_file():
            continue
        m = RAW_PATTERN.match(f.name)
        if m:
            ts = int(m.group(1))
            if ts > latest_ts:
                latest_ts = ts
                latest_file = f
    if not latest_file:
        raise FileNotFoundError('未找到 raw CSV 文件')
    return latest_file, latest_ts

# ================== 清洗步骤 ================== #

def truncate_after_share(text: str) -> str:
    cut_pos = None
    for kw in CUT_KEYWORDS:
        idx = text.find(kw)
        if idx != -1:
            cut_pos = idx if cut_pos is None else min(cut_pos, idx)
    if cut_pos is not None:
        return text[:cut_pos]
    return text


def remove_nav_simple(text: str) -> str:
    for p in NAV_PATTERNS:
        if p in text:
            text = text.replace(p, ' ')
    return text


def remove_nav_regex(text: str) -> str:
    for pat in NAV_REGEX_PATTERNS:
        text = re.sub(pat, ' ', text, flags=re.IGNORECASE)
    return text


def remove_extra_tokens(text: str) -> str:
    # 逐词去掉多余栏目词
    for tk in EXTRA_REMOVE_TOKENS:
        text = text.replace(tk, ' ')
    return text


def remove_source_block(text: str) -> str:
    if not text:
        return text
    # 若发现明确的“【浏览字号 : 大 中 小 】”标记，删除该标记及其之前所有内容，保留正文
    b = BROWSER_MARKER_REGEX.search(text)
    if b:
        return text[b.end():].strip()
    return text


def normalize_whitespace(text: str) -> str:
    text = re.sub(r'\u3000+', ' ', text)
    text = re.sub(r'\s+', ' ', text)
    return text.strip()


def strip_leading_nav_block(text: str) -> str:
    head = text[:600]
    for hint in CONTENT_HINTS:
        pos = head.find(hint)
        if 0 <= pos < 400:
            cut_index = max(0, head.rfind(' ', 0, pos))
            return text[cut_index:]
    return text


def clean_content(raw: str) -> str:
    if not raw:
        return raw
    txt = raw
    txt = truncate_after_share(txt)
    # txt = remove_nav_simple(txt)
    # txt = remove_nav_regex(txt)
    # txt = remove_extra_tokens(txt)
    txt = remove_source_block(txt)  # 新增：裁掉来源+发布日期块及之前
    txt = normalize_whitespace(txt)
    txt = strip_leading_nav_block(txt)
    txt = normalize_whitespace(txt)
    return txt

# ================== 主处理流程 ================== #

def process():
    raw_file, raw_ts = find_latest_raw_file()
    output_name = f'ns_bids_{int(time.time())}_{OUTPUT_SUFFIX}.csv'
    output_path = CSV_DIR / output_name
    print(f'[INFO] 读取: {raw_file.name}')
    cleaned_rows = 0

    with open(raw_file, 'r', encoding='utf-8-sig', newline='') as rf, \
        open(output_path, 'w', encoding='utf-8-sig', newline='') as wf:
        reader = csv.DictReader(rf)
        fieldnames = reader.fieldnames or ['date', 'title', 'url', 'content']
        out_fields = [c for c in fieldnames if c != 'clean_length']  # 移除旧的长度列
        if INCLUDE_LENGTH_FIELD:
            out_fields.append('clean_length')
        writer = csv.DictWriter(wf, fieldnames=out_fields)
        writer.writeheader()
        for row in reader:
            content = row.get('content', '')
            cleaned = clean_content(content)
            row['content'] = cleaned
            # 可选添加清洗后长度
            if INCLUDE_LENGTH_FIELD:
                row['clean_length'] = len(cleaned)
            # 只写需要的列
            writer.writerow({k: row.get(k, '') for k in out_fields})
            cleaned_rows += 1
    print(f'[OK] 清洗完成: {cleaned_rows} 行 -> {output_path.name}')


if __name__ == '__main__':
    process()
