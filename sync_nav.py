Python
import os
import re

NAV_HTML = """    <header class="topbar">
      <a class="brand" href="/">RHTKSW<span>Tools</span></a>
      <nav class="nav-links" aria-label="Main Navigation">
        <a href="/">All Tools</a>
        <a href="/tiktok-shop-fee-calculator/">TikTok Shop</a>
        <a href="/shopify-profit-margin-calculator/">Shopify Margin</a>
        <a href="/stripe-vs-paypal-fee-calculator/">Stripe vs PayPal</a>
        <a href="/guides/">Guides</a>
      </nav>
    </header>"""

# 补充 guides 目录主页（如果存在也一起同步）
PAGES = [
    ("index.html", "/"),
    ("tiktok-shop-fee-calculator/index.html", "/tiktok-shop-fee-calculator/"),
    ("shopify-profit-margin-calculator/index.html", "/shopify-profit-margin-calculator/"),
    ("stripe-vs-paypal-fee-calculator/index.html", "/stripe-vs-paypal-fee-calculator/"),
    ("guides/index.html", "/guides/"),
    ("privacy-policy/index.html", ""),
    ("disclaimer/index.html", ""),
]


def build_page_nav(current_href: str) -> str:
    cleaned = re.sub(r'\s+class="active"', "", NAV_HTML)
    if not current_href:
        return cleaned
    pattern = rf'(<a\b[^>]*href="{re.escape(current_href)}"[^>]*)(>)'
    return re.sub(pattern, r'\1 class="active"\2', cleaned, count=1)


def update_page(file_path: str, href: str) -> None:
    if not os.path.exists(file_path):
        print(f"跳过不存在的文件: {file_path}")
        return

    with open(file_path, "r", encoding="utf-8") as f:
        html = f.read()

    page_nav = build_page_nav(href)

    # 1. 清理之前留下的空占位注释
    html = re.sub(r"<!--\s*将 sample-guide-page\.html.*?-->\s*", "", html, flags=re.DOTALL)

    # 2. 如果页面里还有 <header ...>...</header>，直接替换它
    if re.search(r"<header\b[^>]*>.*?</header>", html, flags=re.DOTALL):
        new_html = re.sub(
            r"<header\b[^>]*>.*?</header>",
            page_nav,
            html,
            count=1,
            flags=re.DOTALL,
        )
    # 3. 如果 <header> 已经被删掉，则在 <div class="container"> 后面自动补回导航栏
    elif '<div class="container">' in html:
        new_html = html.replace(
            '<div class="container">',
            f'<div class="container">\n{page_nav}\n',
            1,
        )
    else:
        print(f"未找到可插入导航栏的位置: {file_path}")
        return

    with open(file_path, "w", encoding="utf-8") as f:
        f.write(new_html)
    print(f"已恢复并同步导航栏: {file_path}")


if __name__ == "__main__":
    for path, href in PAGES:
        update_page(path, href)
