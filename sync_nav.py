import os
import re

NAV_HTML = """
<!-- 将 sample-guide-page.html 中的导航 HTML 粘贴到这里 -->
"""

NAV_CSS = """
/* 将 sample-guide-page.html 中导航栏相关的 CSS 粘贴到这里 */
"""

PAGES = [
    ("index.html", "/"),
    ("tiktok-shop-fee-calculator/index.html", "/tiktok-shop-fee-calculator/"),
    ("shopify-profit-margin-calculator/index.html", "/shopify-profit-margin-calculator/"),
    ("stripe-vs-paypal-fee-calculator/index.html", "/stripe-vs-paypal-fee-calculator/"),
    ("privacy-policy/index.html", "/privacy-policy/"),
    ("disclaimer/index.html", "/disclaimer/"),
]


def set_active_link(nav_block: str, current_href: str) -> str:
    # 先移除已有 active 类，再为当前页面匹配的 href 添加 active
    cleaned = re.sub(r'\s+class="active"', "", nav_block)
    pattern = rf'(<a\b[^>]*href="{re.escape(current_href)}"[^>]*)(>)'
    return re.sub(pattern, r'\1 class="active"\2', cleaned, count=1)


def update_page(file_path: str, href: str) -> None:
    if not os.path.exists(file_path):
        return
    with open(file_path, "r", encoding="utf-8") as f:
        html = f.read()

    page_nav = set_active_link(NAV_HTML.strip(), href)

    # 替换 <header ...>...</header>（若你的导航在 <nav ...>...</nav> 内，可将 header 改为 nav）
    new_html, count = re.subn(
        r"<header\b[^>]*>.*?</header>",
        page_nav,
        html,
        count=1,
        flags=re.DOTALL,
    )
    if count == 0:
        print(f"未在 {file_path} 找到 <header> 标签，请检查原标签名。")
        return

    # 如果页面中有 <style> 标签，可按需在 </style> 前追加 NAV_CSS
    if NAV_CSS.strip() and "</style>" in new_html:
        new_html = new_html.replace("</style>", f"\n{NAV_CSS.strip()}\n</style>", 1)

    with open(file_path, "w", encoding="utf-8") as f:
        f.write(new_html)
    print(f"已更新: {file_path}")


if __name__ == "__main__":
    for path, href in PAGES:
        update_page(path, href)