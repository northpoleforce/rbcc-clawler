import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin
import re
import time
import csv
from dataclasses import dataclass
from typing import List, Set, Optional

BASE_URL = "https://www.gzns.gov.cn/zwgk/ztbxx/"
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36'
}
DETAIL_PATH_KEY = '/zwgk/ztbxx/content/'
DATE_PATTERN = re.compile(r'20\d{2}-\d{2}-\d{2}')
# 输出文件名由时间戳动态生成，不再使用固定名

@dataclass
class BidItem:
    date: str
    title: str
    url: str
    content: str = ''  # 详情正文


# ------------------------------ 基础请求 ------------------------------ #

def fetch(url: str) -> BeautifulSoup:
    resp = requests.get(url, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    resp.encoding = resp.apparent_encoding
    return BeautifulSoup(resp.text, 'lxml')


# ------------------------------ 解析函数 ------------------------------ #

def parse_index(soup: BeautifulSoup):
    """解析索引页，返回基本条目信息（不含正文）。"""
    items = []
    for a in soup.select('a[href]'):
        href = a.get('href')
        if not href or DETAIL_PATH_KEY not in href:
            continue
        title = (a.get('title') or a.get_text(strip=True)).strip()
        li = a.find_parent('li')
        pub_date = ''
        if li:
            # 优先：li 内各 span
            for span in li.find_all('span'):
                t = span.get_text(strip=True)
                if DATE_PATTERN.fullmatch(t):
                    pub_date = t
                    break
            if not pub_date:
                m = DATE_PATTERN.search(li.get_text(" ", strip=True))
                if m:
                    pub_date = m.group(0)
        full_url = urljoin(BASE_URL, href)
        items.append({'title': title, 'url': full_url, 'date': pub_date})
    # 去重
    seen, unique = set(), []
    for it in items:
        if it['url'] in seen:  # pragma: no cover
            continue
        seen.add(it['url'])
        unique.append(it)
    return unique


def extract_main_text(soup: BeautifulSoup) -> str:
    """尽量抽取正文，过滤导航."""
    # 根据常见结构依次尝试
    candidates = [
        'div.article', 'div.article-con', 'div.article_content', 'div.artCon',
        'div.content', 'div.con', 'div.xw-nr', 'div#zoom', 'div.detail-con'
    ]
    for sel in candidates:
        node = soup.select_one(sel)
        if node and len(node.get_text(strip=True)) > 50:  # 过滤过短块
            return clean_text(node.get_text('\n'))
    return clean_text(soup.body.get_text('\n') if soup.body else '')


def clean_text(text: str) -> str:
    text = re.sub(r'\u3000+', ' ', text)
    text = re.sub(r'\s+', ' ', text)
    return text.strip()


def parse_detail(url: str) -> str:
    soup = fetch(url)
    return extract_main_text(soup)


# ------------------------------ 翻页逻辑 ------------------------------ #

def find_next_page(soup: BeautifulSoup, current_url: str) -> Optional[str]:
    """在分页区域寻找“下一页”链接。返回绝对URL或None。"""
    # 常见文字: 下一页, 下页, 下一页>, >
    for a in soup.select('a[href]'):
        text = a.get_text(strip=True)
        if text in ("下一页", "下页", "下一页>", ">"):
            href = a.get('href')
            if not href or href.startswith('javascript') or href == '#':
                continue
            next_url = urljoin(BASE_URL, href)
            # 避免跳回首页
            if next_url == current_url:
                continue
            return next_url
    return None


def crawl_all_pages(max_pages: int = 100, delay: float = 0.6) -> List[dict]:
    """自动从首页开始翻页直到没有下一页或达到上限。返回索引条目列表。"""
    start_url = urljoin(BASE_URL, 'index.html')
    to_visit = [start_url]
    visited: Set[str] = set()
    all_items: List[dict] = []
    page_num = 0
    while to_visit and page_num < max_pages:
        url = to_visit.pop(0)
        if url in visited:
            continue
        visited.add(url)
        page_num += 1
        try:
            soup = fetch(url)
        except Exception as e:
            print(f"[WARN] 页面获取失败 {url}: {e}")
            break
        page_items = parse_index(soup)
        print(f"[INFO] 第 {page_num} 页({url.split('/')[-1]}) 抓到 {len(page_items)} 条")
        all_items.extend(page_items)
        next_url = find_next_page(soup, url)
        if next_url and next_url not in visited:
            to_visit.append(next_url)
        else:
            print("[INFO] 未发现下一页，结束。")
            break
        time.sleep(delay)
    # 去重
    seen, dedup = set(), []
    for it in all_items:
        if it['url'] in seen:
            continue
        seen.add(it['url'])
        dedup.append(it)
    return dedup


# ------------------------------ 输出保存 ------------------------------ #

def generate_output_filename(prefix: str = 'ns_bids') -> str:
    ts = int(time.time())  # 时间戳（秒）
    return f"{prefix}_{ts}_raw.csv"


def save_to_csv(bids: List[BidItem], path: str):
    with open(path, 'w', newline='', encoding='utf-8-sig') as f:
        writer = csv.writer(f)
        writer.writerow(['date', 'title', 'url', 'content'])
        for b in bids:
            writer.writerow([b.date, b.title, b.url, b.content])
    print(f"[OK] 已保存 {len(bids)} 条到 {path}")


# ------------------------------ 主流程 ------------------------------ #

def main():
    # 自动翻页抓取所有页
    index_items = crawl_all_pages()
    print(f"[INFO] 索引去重后共 {len(index_items)} 条，将逐条抓取正文…")

    bids: List[BidItem] = []
    for i, meta in enumerate(index_items, 1):
        url = meta['url']
        print(f"[DETAIL] ({i}/{len(index_items)}) 获取: {url}")
        try:
            content = parse_detail(url)
        except Exception as e:
            content = f"ERROR: {e}"
        bids.append(BidItem(date=meta['date'], title=meta['title'], url=url, content=content))
        time.sleep(0.4)  # 轻微间隔，避免压力

    output_file = generate_output_filename()
    save_to_csv(bids, output_file)

    # 控制台展示前 2 条预览
    for sample in bids[:2]:
        print("--- 预览 ---")
        print(f"日期: {sample.date}\n标题: {sample.title}\nURL: {sample.url}\n正文前120字: {sample.content[:120]}")


if __name__ == '__main__':
    main()
