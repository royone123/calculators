#!/usr/bin/env python3
"""
RHTKSW Tools — GitHub Actions Automated Daily SEO/GEO Guide Generator
Uses shared /assets/style.css?v=202612 and unified topbar + footer with /about/.
"""

import csv
import datetime
import json
import os
import re
import sys
import urllib.request

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
AUTO_DIR = os.path.dirname(os.path.abspath(__file__))
TOPICS_PATH = os.path.join(AUTO_DIR, "topics.csv")
HISTORY_PATH = os.path.join(AUTO_DIR, "published_history.json")

SITE_BASE_URL = os.getenv("SITE_BASE_URL", "https://rhtksw.com").rstrip("/")
ADSENSE_CLIENT = os.getenv("ADSENSE_CLIENT", "ca-pub-8515570050559094")
ADSENSE_SLOT = os.getenv("ADSENSE_SLOT", "6050487034")
LLM_API_KEY = os.getenv("LLM_API_KEY", "").strip()
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1").rstrip("/")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen-plus")


def load_history():
    if not os.path.exists(HISTORY_PATH):
        return []
    with open(HISTORY_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def save_history(history):
    with open(HISTORY_PATH, "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=2)


def pick_next_topic(published_slugs):
    with open(TOPICS_PATH, "r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            slug = row["slug"].strip()
            if slug and slug not in published_slugs:
                return row
    return None


def call_llm(topic):
    if not LLM_API_KEY:
        raise RuntimeError("Missing LLM_API_KEY environment variable.")

    system_prompt = (
        "You are a senior ecommerce unit economics analyst writing practical, math-backed guides "
        "for RHTKSW Tools (https://rhtksw.com/). Write in clear, natural, authoritative American English. "
        "Never use generic AI fluff ('In today's fast-paced digital landscape', 'delve', 'tapestry', 'game-changer', 'unlock'). "
        "Every article MUST include concrete numbers, realistic 2026 fee tables, worked math examples, and actionable thresholds. "
        "Return ONLY valid JSON with exact keys: meta_description, intro_summary, key_takeaways (array of 3 strings), "
        "sections (array of 3-4 objects with heading and html_body using <p>, <table>, <ul>, <div>), "
        "and faqs (array of 3 objects with question and answer)."
    )

    user_prompt = f"""Write a comprehensive, non-generic 2026 ecommerce guide for the following topic:
- Title: {topic['title']}
- Target Search Query: {topic['keyword']}
- Category: {topic['category']} ({topic['market']} market)
- Linked Interactive Calculator: {topic['tool_name']} ({SITE_BASE_URL}{topic['tool_slug']})

Requirements:
1. Length: ~900 to 1,200 words total across sections.
2. Include at least one clean HTML <table> comparing fee tiers, order values ($25, $50, $100, $250), or break-even scenarios with exact dollar and percentage math.
3. Include a step-by-step worked example with real numbers (Selling Price, COGS, Shipping, Platform/Payment Fees, Net Profit, Net Margin %).
4. Naturally reference our free "{topic['tool_name']}" so readers can test their own numbers.
5. Output strictly valid JSON (no markdown code fences)."""

    payload = {
        "model": LLM_MODEL,
        "temperature": 0.45,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }

    req = urllib.request.Request(
        f"{LLM_BASE_URL}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {LLM_API_KEY}",
        },
        method="POST",
    )

    with urllib.request.urlopen(req, timeout=120) as resp:
        raw = json.loads(resp.read().decode("utf-8"))

    content = raw["choices"][0]["message"]["content"].strip()
    content = re.sub(r"^```(?:json)?\s*", "", content)
    content = re.sub(r"\s*```$", "", content)
    return json.loads(content)


def escape_html(text):
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def render_article_html(topic, data, pub_date_iso, pub_date_human):
    canonical = f"{SITE_BASE_URL}/guides/{topic['slug']}/"
    tool_url = topic["tool_slug"]

    takeaways_li = "\n".join(
        f"        <li>{escape_html(item)}</li>" for item in data.get("key_takeaways", [])
    )

    sections_html = []
    for sec in data.get("sections", []):
        h = escape_html(sec.get("heading", ""))
        body = sec.get("html_body", "")
        sections_html.append(f"      <section>\n        <h2>{h}</h2>\n        {body}\n      </section>")
    sections_joined = "\n\n".join(sections_html)

    faqs = data.get("faqs", [])
    faq_blocks = []
    faq_schema_entities = []
    for item in faqs:
        q = item.get("question", "")
        a = item.get("answer", "")
        faq_blocks.append(
            f"""        <div class="faq-item">
          <div class="faq-q">{escape_html(q)}</div>
          <div class="faq-a">{escape_html(a)}</div>
        </div>"""
        )
        faq_schema_entities.append(
            {
                "@type": "Question",
                "name": q,
                "acceptedAnswer": {"@type": "Answer", "text": a},
            }
        )

    schema_obj = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "Article",
                "headline": topic["title"],
                "description": data.get("meta_description", ""),
                "datePublished": pub_date_iso,
                "dateModified": pub_date_iso,
                "author": {"@type": "Organization", "name": "RHTKSW Tools"},
                "publisher": {"@type": "Organization", "name": "RHTKSW Tools", "url": f"{SITE_BASE_URL}/"},
                "mainEntityOfPage": canonical,
            },
            {
                "@type": "FAQPage",
                "mainEntity": faq_schema_entities,
            },
        ],
    }

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{escape_html(topic['title'])} | RHTKSW Tools</title>
  <meta name="description" content="{escape_html(data.get('meta_description', ''))}" />
  <link rel="canonical" href="{canonical}" />
  <link rel="stylesheet" href="/assets/style.css?v=202612" />
  <style>
    .meta-bar {{ display: flex; gap: 12px; flex-wrap: wrap; font-size: 12.5px; color: var(--text-light); margin-bottom: 12px; }}
    .takeaways h2 {{ font-size: 15px; margin-bottom: 8px; color: var(--primary); }}
    .takeaways ul {{ padding-left: 18px; color: var(--text-muted); font-size: 14.5px; }}
    .article-card section {{ margin-top: 24px; }}
  </style>
  <script type="application/ld+json">{json.dumps(schema_obj, ensure_ascii=False)}</script>
  <script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={ADSENSE_CLIENT}" crossorigin="anonymous"></script>
</head>
<body>
  <div class="container">
    <header class="topbar">
      <a class="brand" href="/">RHTKSW<span>Tools</span></a>
      <nav class="nav-links" aria-label="Main Navigation">
        <a href="/">All Tools</a>
        <a href="/tiktok-shop-fee-calculator/">TikTok Shop</a>
        <a href="/shopify-profit-margin-calculator/">Shopify Margin</a>
        <a href="/stripe-vs-paypal-fee-calculator/">Stripe vs PayPal</a>
        <a href="/guides/" class="active">Guides</a>
        <a href="/about/">About</a>
      </nav>
    </header>

    <article class="article-card">
      <div class="meta-bar">
        <span class="tag">{escape_html(topic['category'])}</span>
        <span>Updated: {pub_date_human}</span>
        <span>Market: {escape_html(topic['market'])}</span>
      </div>
      <h1>{escape_html(topic['title'])}</h1>
      <p class="lead">{escape_html(data.get('intro_summary', ''))}</p>

      <div class="takeaways">
        <h2>Key Takeaways</h2>
        <ul>
{takeaways_li}
        </ul>
      </div>

      <div class="cta-box">
        <div>
          <strong>Run Your Own Numbers:</strong> Test exact margins &amp; fees with our free 2026 {escape_html(topic['tool_name'])}.
        </div>
        <a class="cta-btn" href="{tool_url}">Open Calculator &rarr;</a>
      </div>

{sections_joined}

      <div class="ad-slot-wrapper" aria-label="Advertisement">
        <span class="ad-label">Advertisement</span>
        <ins class="adsbygoogle"
             style="display:block"
             data-ad-client="{ADSENSE_CLIENT}"
             data-ad-slot="{ADSENSE_SLOT}"
             data-ad-format="auto"
             data-full-width-responsive="true"></ins>
        <script>(adsbygoogle = window.adsbygoogle || []).push({{}});</script>
      </div>

      <section>
        <h2>Frequently Asked Questions</h2>
{chr(10).join(faq_blocks)}
      </section>

      <div class="cta-box">
        <div>
          <strong>Ready to verify your per-order net profit?</strong>
        </div>
        <a class="cta-btn" href="{tool_url}">Try {escape_html(topic['tool_name'])} &rarr;</a>
      </div>
    </article>

    <footer class="site-footer">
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
    </footer>
  </div>
</body>
</html>
"""


def rebuild_guides_index(history):
    guides_dir = os.path.join(REPO_ROOT, "guides")
    os.makedirs(guides_dir, exist_ok=True)

    cards = []
    for item in reversed(history):
        cards.append(
            f"""      <a class="guide-card" href="/guides/{escape_html(item['slug'])}/">
        <span class="tag">{escape_html(item['category'])} &bull; {escape_html(item['date'])}</span>
        <h2>{escape_html(item['title'])}</h2>
        <p>{escape_html(item['summary'])}</p>
      </a>"""
        )

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>2026 Ecommerce Fee &amp; Unit Economics Guides | RHTKSW Tools</title>
  <meta name="description" content="Practical 2026 guides on TikTok Shop seller fees, Shopify break-even ROAS, Stripe vs PayPal processing rates, and ecommerce unit economics." />
  <link rel="canonical" href="{SITE_BASE_URL}/guides/" />
  <link rel="stylesheet" href="/assets/style.css?v=202612" />
  <style>
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(290px, 1fr)); gap: 16px; }}
    .guide-card {{ display: block; background: var(--bg-card); border: 1px solid var(--border-color); border-radius: 12px; padding: 18px; text-decoration: none; color: inherit; }}
    .guide-card:hover {{ border-color: var(--accent); }}
    .guide-card .tag {{ margin-bottom: 8px; }}
    .guide-card h2 {{ font-size: 16.5px; margin-bottom: 6px; color: var(--text-main); }}
    .guide-card p {{ font-size: 13.5px; color: var(--text-muted); }}
  </style>
  <script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={ADSENSE_CLIENT}" crossorigin="anonymous"></script>
</head>
<body>
  <div class="container">
    <header class="topbar">
      <a class="brand" href="/">RHTKSW<span>Tools</span></a>
      <nav class="nav-links" aria-label="Main Navigation">
        <a href="/">All Tools</a>
        <a href="/tiktok-shop-fee-calculator/">TikTok Shop</a>
        <a href="/shopify-profit-margin-calculator/">Shopify Margin</a>
        <a href="/stripe-vs-paypal-fee-calculator/">Stripe vs PayPal</a>
        <a href="/guides/" class="active">Guides</a>
        <a href="/about/">About</a>
      </nav>
    </header>
    <h1>2026 Ecommerce Fee &amp; Margin Guides</h1>
    <p class="lead">Math-backed breakdowns of platform commissions, payment gateway fees, and paid acquisition thresholds.</p>
    <div class="grid">
{chr(10).join(cards)}
    </div>
    <footer class="site-footer">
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
    </footer>
  </div>
</body>
</html>
"""
    with open(os.path.join(guides_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)


def rebuild_sitemap(history):
    urls = [
        (f"{SITE_BASE_URL}/", "1.0"),
        (f"{SITE_BASE_URL}/tiktok-shop-fee-calculator/", "0.9"),
        (f"{SITE_BASE_URL}/shopify-profit-margin-calculator/", "0.9"),
        (f"{SITE_BASE_URL}/stripe-vs-paypal-fee-calculator/", "0.9"),
        (f"{SITE_BASE_URL}/guides/", "0.8"),
        (f"{SITE_BASE_URL}/about/", "0.6"),
        (f"{SITE_BASE_URL}/privacy-policy/", "0.3"),
        (f"{SITE_BASE_URL}/disclaimer/", "0.3"),
    ]
    for item in history:
        urls.append((f"{SITE_BASE_URL}/guides/{item['slug']}/", "0.75"))

    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for loc, prio in urls:
        lines.append(f"  <url><loc>{loc}</loc><priority>{prio}</priority></url>")
    lines.append("</urlset>")

    with open(os.path.join(REPO_ROOT, "sitemap.xml"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main():
    history = load_history()
    published_slugs = {item["slug"] for item in history}

    topic = pick_next_topic(published_slugs)
    if not topic:
        print("All topics in topics.csv have already been published.")
        sys.exit(0)

    print(f"Generating article for slug: {topic['slug']} ...")
    article_data = call_llm(topic)

    now = datetime.datetime.now(datetime.timezone.utc)
    pub_date_iso = now.strftime("%Y-%m-%d")
    pub_date_human = now.strftime("%B %d, %Y")

    article_dir = os.path.join(REPO_ROOT, "guides", topic["slug"])
    os.makedirs(article_dir, exist_ok=True)
    article_html = render_article_html(topic, article_data, pub_date_iso, pub_date_human)

    with open(os.path.join(article_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(article_html)

    history.append(
        {
            "slug": topic["slug"],
            "title": topic["title"],
            "category": topic["category"],
            "summary": article_data.get("meta_description", ""),
            "date": pub_date_iso,
        }
    )
    save_history(history)

    rebuild_guides_index(history)
    rebuild_sitemap(history)
    print(f"Done! Published: {SITE_BASE_URL}/guides/{topic['slug']}/")


if __name__ == "__main__":
    main()
