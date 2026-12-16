import os
import re

CSS_LINK = '  <link rel="stylesheet" href="/assets/style.css?v=202612" />'

NAV_HTML = """    <header class="topbar">
      <a class="brand" href="/">RHTKSW<span>Tools</span></a>
      <nav class="nav-links" aria-label="Main Navigation">
        <a href="/">All Tools</a>
        <a href="/tiktok-shop-fee-calculator/">TikTok Shop</a>
        <a href="/shopify-profit-margin-calculator/">Shopify Margin</a>
        <a href="/stripe-vs-paypal-fee-calculator/">Stripe vs PayPal</a>
        <a href="/guides/">Guides</a>
        <a href="/about/">About</a>
      </nav>
    </header>"""

FOOTER_HTML = """    <footer class="site-footer">
      <div class="footer-links">
        <a href="/">Home</a>
        <a href="/guides/">Guides</a>
        <a href="/tiktok-shop-fee-calculator/">TikTok Shop Calculator</a>
        <a href="/shopify-profit-margin-calculator/">Shopify Margin Calculator</a>
        <a href="/stripe-vs-paypal-fee-calculator/">Stripe vs PayPal Calculator</a>
        <a href="/about/">About</a>
        <a href="/privacy-policy/">Privacy Policy</a>
        <a href="/disclaimer/">Disclaimer</a>
      </div>
      <p>&copy; 2026 RHTKSW Tools. Free ecommerce fee &amp; margin calculators for planning purposes only.</p>
    </footer>"""

PAGES = [
    ("index.html", "/"),
    ("tiktok-shop-fee-calculator/index.html", "/tiktok-shop-fee-calculator/"),
    ("shopify-profit-margin-calculator/index.html", "/shopify-profit-margin-calculator/"),
    ("stripe-vs-paypal-fee-calculator/index.html", "/stripe-vs-paypal-fee-calculator/"),
    ("guides/index.html", "/guides/"),
    ("about/index.html", "/about/"),
    ("privacy-policy/index.html", ""),
    ("disclaimer/index.html", ""),
]


def build_page_nav(current_href: str) -> str:
    cleaned = re.sub(r'\s+class="active"', "", NAV_HTML)
    if not current_href:
        return cleaned
    pattern = rf'(<a\b[^>]*href="{re.escape(current_href)}"[^>]*)(>)'
    return re.sub(pattern, r'\1 class="active"\2', cleaned, count=1)


def ensure_shared_css(html: str) -> str:
    # Remove older versioned link if present, then insert clean link before </head>
    html = re.sub(r'\s*<link\b[^>]*href="/assets/style\.css[^"]*"[^>]*/?>', "", html)
    if "</head>" in html:
        html = html.replace("</head>", f"{CSS_LINK}\n</head>", 1)
    return html


def update_page(file_path: str, href: str) -> None:
    if not os.path.exists(file_path):
        print(f"Skip missing file: {file_path}")
        return

    with open(file_path, "r", encoding="utf-8") as f:
        html = f.read()

    html = ensure_shared_css(html)
    page_nav = build_page_nav(href)

    # Sync <header>
    if re.search(r"<header\b[^>]*>.*?</header>", html, flags=re.DOTALL):
        html = re.sub(r"<header\b[^>]*>.*?</header>", page_nav, html, count=1, flags=re.DOTALL)
    elif '<div class="container">' in html:
        html = html.replace('<div class="container">', f'<div class="container">\n{page_nav}\n', 1)

    # Sync <footer>
    if re.search(r"<footer\b[^>]*>.*?</footer>", html, flags=re.DOTALL):
        html = re.sub(r"<footer\b[^>]*>.*?</footer>", FOOTER_HTML, html, count=1, flags=re.DOTALL)

    with open(file_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Synced CSS, Nav & Footer: {file_path}")


if __name__ == "__main__":
    for path, href in PAGES:
        update_page(path, href)
    # Also sync existing published guide articles under guides/<slug>/index.html
    if os.path.isdir("guides"):
        for entry in sorted(os.listdir("guides")):
            sub_idx = os.path.join("guides", entry, "index.html")
            if os.path.isfile(sub_idx):
                update_page(sub_idx, "/guides/")
