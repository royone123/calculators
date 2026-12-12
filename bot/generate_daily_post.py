#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""RHTKSW Tools - daily SEO/GEO guide generator for GitHub Pages.

Zero third-party dependencies: Python standard library only.

Pipeline
  1. pick the next unpublished topic (bot/topics.csv queue, then an auto-expanded
     long-tail matrix so the queue can never run dry)
  2. ask GLM (default glm-4-flash) for an outline + one call per section
  3. compute every fee, margin and break-even number locally from bot/facts_2026.json
     (the model never gets to invent a rate)
  4. render guides/<slug>/index.html with Article + FAQPage + BreadcrumbList JSON-LD
  5. rebuild guides index, category hubs, archive, sitemap.xml, llms.txt, feed.xml
  6. commit + push to the GitHub Pages repo (skip with --no-push)

Usage
  python generate_daily_post.py                 # normal daily run
  python generate_daily_post.py --mock          # render a sample page, no API call
  python generate_daily_post.py --dry-run       # generate + validate, write nothing
  python generate_daily_post.py --date 2026-12-01 --no-push   # backfill
  python generate_daily_post.py --slug <slug> --force         # rewrite one guide
  python generate_daily_post.py --check-facts   # print the fee review checklist
"""

import argparse
import csv
import datetime
import json
import os
import re
import socket
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from html.parser import HTMLParser

BEIJING = datetime.timezone(datetime.timedelta(hours=8))
BOT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_REPO_ROOT = os.path.dirname(BOT_DIR)

DEFAULT_BASE_URL = "https://open.bigmodel.cn/api/paas/v4"
DEFAULT_MODEL = "glm-4-flash"

BANNED_PHRASES = [
    "in today's fast-paced",
    "fast-paced digital landscape",
    "delve into",
    "delve",
    "tapestry",
    "game-changer",
    "game changer",
    "unlock the",
    "unlock your",
    "navigate the landscape",
    "it's important to note that",
    "in conclusion",
    "elevate your",
    "seamless",
    "revolutionize",
    "supercharge",
    "skyrocket",
]

BANNED_TAGS = {
    "script", "style", "iframe", "object", "embed", "form", "input",
    "button", "link", "meta", "svg", "img", "video", "audio",
}

ALLOWED_TAGS = {
    "p", "ul", "ol", "li", "strong", "em", "b", "i", "br",
    "h3", "h4", "blockquote", "code", "a",
}


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #

def log(msg):
    stamp = datetime.datetime.now(BEIJING).strftime("%H:%M:%S")
    print("[{0}] {1}".format(stamp, msg), flush=True)


def warn(msg):
    log("WARN  " + msg)


def fail(msg):
    log("ERROR " + msg)


def escape_html(text):
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def slugify(text):
    text = unicodedata.normalize("NFKD", str(text))
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text or "item"


def money(value):
    value = round(float(value), 2) + 0.0
    sign = "-" if value < 0 else ""
    return "{0}${1:,.2f}".format(sign, abs(value))


def fmt_pct(value, digits=None):
    value = round(float(value) + 0.0, 2)
    if digits is None:
        text = ("{0:.2f}".format(value)).rstrip("0").rstrip(".")
    else:
        text = "{0:.{1}f}".format(value, digits)
    return text + "%"


def pct(value, digits=1):
    return fmt_pct(value, digits)


def read_text(path):
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def write_text(path, text):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def save_json(path, data):
    write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def word_count(text):
    text = re.sub(r"<[^>]+>", " ", text)
    return len(re.findall(r"[A-Za-z0-9$%'\-]+", text))


def human_date(d):
    return "{0} {1}, {2}".format(d.strftime("%B"), d.day, d.year)


# --------------------------------------------------------------------------- #
# config
# --------------------------------------------------------------------------- #

def build_config(args):
    repo_root = args.repo_root or os.environ.get("REPO_ROOT") or DEFAULT_REPO_ROOT
    repo_root = os.path.abspath(repo_root)

    cfg = {
        "repo_root": repo_root,
        "site_base_url": (os.environ.get("SITE_BASE_URL") or "https://rhtksw.com").rstrip("/"),
        "adsense_client": os.environ.get("ADSENSE_CLIENT") or "ca-pub-8515570050559094",
        "adsense_slot": os.environ.get("ADSENSE_SLOT") or "6050487034",
        "api_key": (
            os.environ.get("ZHIPU_API_KEY")
            or os.environ.get("GLM_API_KEY")
            or ""
        ).strip(),
        "base_url": (os.environ.get("GLM_BASE_URL") or DEFAULT_BASE_URL).rstrip("/"),
        "model": os.environ.get("GLM_MODEL") or DEFAULT_MODEL,
        "fallback_models": [
            m.strip() for m in (os.environ.get("GLM_FALLBACK_MODELS") or "").split(",") if m.strip()
        ],
        "max_attempts": int(os.environ.get("GLM_MAX_ATTEMPTS") or 4),
        "timeout": int(os.environ.get("GLM_TIMEOUT") or 180),
        "article_attempts": int(os.environ.get("ARTICLE_ATTEMPTS") or 2),
        "git_push": (os.environ.get("GIT_PUSH", "1") not in ("0", "false", "False", "")),
        "git_branch": os.environ.get("GIT_BRANCH") or "main",
        "git_user_name": os.environ.get("GIT_USER_NAME") or "rhtksw-bot",
        "git_user_email": os.environ.get("GIT_USER_EMAIL") or "bot@rhtksw.com",
        "indexnow_key": os.environ.get("INDEXNOW_KEY") or "",
        "allow_unverified_facts": os.environ.get("ALLOW_UNVERIFIED_FACTS", "0") in ("1", "true", "True"),
        "mock": args.mock,
        "dry_run": args.dry_run,
        "force": args.force,
        # a mock run is a layout preview: it must never reach the live site
        "push": (not args.no_push) and not args.mock,
    }

    cfg["topics_path"] = os.path.join(BOT_DIR, "topics.csv")
    cfg["facts_path"] = os.environ.get("GLM_FACTS_FILE") or os.path.join(BOT_DIR, "facts_2026.json")
    cfg["history_path"] = os.path.join(BOT_DIR, "published_history.json")
    cfg["lock_path"] = os.path.join(BOT_DIR, ".run.lock")
    return cfg


# --------------------------------------------------------------------------- #
# content sanitising + lenient JSON
# --------------------------------------------------------------------------- #

class _Cleaner(HTMLParser):
    def __init__(self):
        HTMLParser.__init__(self, convert_charrefs=True)
        self.out = []
        self.stack = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in BANNED_TAGS:
            return
        if tag == "br":
            self.out.append("<br />")
            return
        if tag not in ALLOWED_TAGS:
            return
        if tag == "a":
            href = dict(attrs).get("href", "")
            if not href or href.lower().startswith(("javascript:", "data:", "vbscript:")):
                return
            self.out.append('<a href="{0}">'.format(escape_html(href)))
            self.stack.append("a")
            return
        self.out.append("<{0}>".format(tag))
        self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        if tag.lower() == "br":
            self.out.append("<br />")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag not in self.stack:
            return
        while self.stack:
            open_tag = self.stack.pop()
            if open_tag not in ("br",):
                self.out.append("</{0}>".format(open_tag))
            if open_tag == tag:
                break

    def handle_data(self, data):
        self.out.append(escape_html(data))

    def finish(self):
        while self.stack:
            open_tag = self.stack.pop()
            if open_tag not in ("br",):
                self.out.append("</{0}>".format(open_tag))
        return "".join(self.out)


def sanitize_html(html):
    if not html:
        return ""
    parser = _Cleaner()
    parser.feed(str(html))
    parser.close()
    cleaned = parser.finish()
    cleaned = re.sub(r"(<p>\s*</p>)+", "", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def json_from_text(text):
    if not text:
        return None
    raw = str(text).strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw).strip()
    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    body = raw[start:end + 1]
    candidates = [
        body,
        re.sub(r",\s*([}\]])", r"\1", body),
        body.replace("\u201c", '"').replace("\u201d", '"').replace("\u2019", "'"),
    ]
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except Exception:
            continue
    return None


# --------------------------------------------------------------------------- #
# GLM chat client
# --------------------------------------------------------------------------- #

class ModelError(RuntimeError):
    pass


RETRYABLE = (408, 409, 425, 429, 500, 502, 503, 504)


def _post(url, payload, api_key, timeout):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer {0}".format(api_key),
            "Accept": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def chat(cfg, messages, label, temperature=0.45, max_tokens=2600, expect_json=False):
    if not cfg["api_key"]:
        raise ModelError("ZHIPU_API_KEY is not set")
    url = cfg["base_url"] + "/chat/completions"
    models = [cfg["model"]] + list(cfg["fallback_models"])
    last_error = None

    for model in models:
        for attempt in range(1, cfg["max_attempts"] + 1):
            payload = {
                "model": model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "stream": False,
            }
            try:
                raw = _post(url, payload, cfg["api_key"], cfg["timeout"])
            except urllib.error.HTTPError as exc:
                detail = ""
                try:
                    detail = exc.read().decode("utf-8", "replace")[:400]
                except Exception:
                    pass
                last_error = "HTTP {0} {1}".format(exc.code, detail)
                if exc.code in RETRYABLE and attempt < cfg["max_attempts"]:
                    wait = min(2 ** attempt, 30) + (0.3 * attempt)
                    warn("{0}: {1} - retry {2}/{3} in {4:.1f}s".format(
                        label, last_error, attempt, cfg["max_attempts"], wait))
                    time.sleep(wait)
                    continue
                break
            except (urllib.error.URLError, socket.timeout, TimeoutError) as exc:
                last_error = "network: {0}".format(exc)
                if attempt < cfg["max_attempts"]:
                    wait = min(2 ** attempt, 30)
                    warn("{0}: {1} - retry in {2:.0f}s".format(label, last_error, wait))
                    time.sleep(wait)
                    continue
                break

            try:
                content = raw["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError):
                last_error = "unexpected response envelope: {0}".format(str(raw)[:200])
                break

            if not expect_json:
                if content and content.strip():
                    return content.strip()
                last_error = "empty completion"
                continue

            parsed = json_from_text(content)
            if parsed:
                return parsed
            last_error = "model did not return valid JSON"
            if attempt < cfg["max_attempts"]:
                messages = list(messages) + [
                    {"role": "assistant", "content": str(content)[:1200]},
                    {
                        "role": "user",
                        "content": (
                            "That reply could not be parsed as JSON. Reply again with ONLY a "
                            "single valid JSON object, no markdown fences, no commentary."
                        ),
                    },
                ]
                time.sleep(1.5)

        if last_error:
            warn("{0}: model {1} failed ({2})".format(label, model, last_error))

    raise ModelError("{0}: all attempts failed ({1})".format(label, last_error))


# --------------------------------------------------------------------------- #
# facts + fee maths
# --------------------------------------------------------------------------- #

def load_facts(path):
    facts = load_json(path)
    if not facts:
        raise SystemExit("Missing facts file: {0}".format(path))
    if not facts.get("verified"):
        warn("facts_2026.json is marked verified=false. Run --check-facts and confirm every rate.")
    return facts


def fee_allowlist(facts):
    numbers = set()
    for tool in facts.get("tools", {}).values():
        for provider in tool.get("providers", []):
            numbers.add(round(float(provider.get("pct", 0)), 2))
        for row in tool.get("table", {}).get("rows", []):
            for cell in row:
                for match in re.findall(r"(\d+(?:\.\d+)?)\s*%", str(cell)):
                    numbers.add(round(float(match), 2))
                for match in re.findall(r"\$(\d+(?:\.\d+)?)", str(cell)):
                    numbers.add(round(float(match), 2))
    for value in range(0, 101, 5):
        numbers.add(float(value))
    return numbers


def fee_context_warnings(text, allowed):
    """Percentages attached to fee words must appear in the facts file."""
    hits = []
    pattern_a = re.compile(
        r"(\d+(?:\.\d+)?)\s*%\s*(?:referral|commission|surcharge|processing|gateway|fee|rate|take\s*rate)",
        re.I)
    pattern_b = re.compile(
        r"(?:referral|commission|surcharge|processing|gateway|take\s*rate|fixed\s*fee)[^.\d]{0,25}"
        r"(\d+(?:\.\d+)?)\s*%",
        re.I)
    for pattern in (pattern_a, pattern_b):
        for match in pattern.finditer(text):
            value = round(float(match.group(1)), 2)
            if value not in allowed:
                hits.append(match.group(0).strip())
    return hits


def compute_example(facts, tool_slug, inputs):
    tool = facts["tools"].get(tool_slug)
    if not tool:
        raise ModelError("No facts configured for tool {0}".format(tool_slug))

    price = max(1.0, float(inputs["selling_price"]))
    discount = min(max(float(inputs.get("discount_pct", 0)), 0.0), 70.0)
    cogs = min(max(float(inputs["cogs"]), 0.0), price * 0.95)
    shipping = max(float(inputs.get("shipping_cost", 0.0)), 0.0)
    affiliate = min(max(float(inputs.get("affiliate_pct", 0.0)), 0.0), 40.0)
    ad_cost = max(float(inputs.get("ad_cost_per_order", 0.0)), 0.0)
    returns = min(max(float(inputs.get("return_reserve_pct", 0.0)), 0.0), 15.0)

    net_price = price * (1 - discount / 100.0)
    affiliate_cost = net_price * affiliate / 100.0
    returns_cost = net_price * returns / 100.0

    variants = []
    for provider in tool.get("providers", []):
        p_pct = float(provider.get("pct", 0.0))
        p_fixed = float(provider.get("fixed", 0.0))
        fee = net_price * p_pct / 100.0 + p_fixed
        total_cost = cogs + shipping + affiliate_cost + returns_cost + fee + ad_cost
        net_profit = net_price - total_cost
        net_margin = (net_profit / net_price * 100.0) if net_price else 0.0
        variable = (p_pct + affiliate + returns) / 100.0
        fixed_cost = p_fixed + cogs + shipping + ad_cost
        breakeven = (fixed_cost / (1 - variable)) if variable < 0.95 else None
        lines = []
        if discount > 0:
            lines.append(("Selling price", price, None))
            lines.append(("Seller discount ({0})".format(fmt_pct(discount)),
                          -price * discount / 100.0, None))
            lines.append(("Net item revenue", net_price, 100.0))
        else:
            lines.append(("Net revenue (selling price)", net_price, 100.0))
        lines.extend([
            ("Product cost (COGS)", -cogs, -cogs / net_price * 100.0),
            ("Shipping and fulfillment", -shipping, -shipping / net_price * 100.0),
        ])
        if affiliate > 0:
            lines.append(("Affiliate / creator payout ({0})".format(fmt_pct(affiliate)),
                          -affiliate_cost, -affiliate_cost / net_price * 100.0))
        if returns > 0:
            lines.append(("Return / refund reserve ({0})".format(fmt_pct(returns)),
                          -returns_cost, -returns_cost / net_price * 100.0))
        short_name = re.sub(r"\s*\([^)]*\)\s*$", "", provider.get("name", "Platform fee"))
        lines.append(("{0} ({1}{2})".format(
            short_name,
            fmt_pct(p_pct),
            (" + " + money(p_fixed)) if p_fixed else ""),
            -fee, -fee / net_price * 100.0))
        if ad_cost > 0:
            lines.append(("Paid ads per order", -ad_cost, -ad_cost / net_price * 100.0))
        lines.append(("Net profit per order", net_profit, net_margin))
        variants.append({
            "provider": provider.get("name", "Platform"),
            "provider_short": short_name,
            "lines": lines,
            "net_profit": net_profit,
            "net_margin": net_margin,
            "breakeven_price": breakeven,
        })

    return {
        "product": str(inputs.get("product") or "Your product").strip()[:80],
        "label": tool.get("label", "Platform"),
        "net_price": net_price,
        "discount_pct": discount,
        "variants": variants,
    }


def fee_table(tool_slug, facts):
    tool = facts["tools"].get(tool_slug) or {}
    table = tool.get("table") or {}
    return {
        "caption": table.get("caption", ""),
        "columns": table.get("columns", []),
        "rows": table.get("rows", []),
    }


# --------------------------------------------------------------------------- #
# topic planning
# --------------------------------------------------------------------------- #

AUTO_PROFILES = [
    {
        "tool_slug": "/tiktok-shop-fee-calculator/",
        "tool_name": "TikTok Shop Fee & Profit Calculator",
        "category": "TikTok Shop",
        "market": "US",
        "platform": "TikTok Shop",
    },
    {
        "tool_slug": "/shopify-profit-margin-calculator/",
        "tool_name": "Shopify Profit Margin Calculator",
        "category": "Shopify",
        "market": "US",
        "platform": "Shopify",
    },
    {
        "tool_slug": "/stripe-vs-paypal-fee-calculator/",
        "tool_name": "Stripe vs. PayPal Fee Calculator",
        "category": "Payments",
        "market": "US",
        "platform": "Stripe and PayPal",
    },
]

AUTO_BANDS = [
    (19.99, "$20"),
    (34.99, "$35"),
    (49.99, "$50"),
    (89.99, "$90"),
    (149.99, "$150"),
    (299.99, "$299"),
]

AUTO_ANGLES = [
    ("net-profit", "{band} {platform} Order: Where the Net Profit Actually Comes From"),
    ("margin-benchmark", "What Net Margin a {band} {platform} Order Should Earn in 2026"),
    ("fee-drag", "Fee Drag on a {band} {platform} Order, Line by Line"),
    ("breakeven", "Break-Even Price for a {band} {platform} Product After Fees"),
    ("discount-room", "How Deep You Can Discount a {band} {platform} Product Before Margin Dies"),
]

STOPWORDS = {
    "the", "a", "an", "for", "on", "of", "to", "and", "in", "with", "your", "you",
    "how", "what", "is", "are", "vs", "versus", "s", "it", "at", "from", "by",
}


def title_tokens(title):
    words = re.findall(r"[a-z0-9]+", str(title).lower())
    return {w for w in words if w not in STOPWORDS and len(w) > 2}


def title_overlap(a, b):
    ta, tb = title_tokens(a), title_tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / float(len(ta | tb))


def load_topics(path):
    with open(path, "r", encoding="utf-8-sig") as fh:
        return [row for row in csv.DictReader(fh) if (row.get("slug") or "").strip()]


def auto_topics(history):
    known = [item.get("title", "") for item in history]
    published = {item.get("slug") for item in history}
    out = []
    for _price, band in AUTO_BANDS:
        for angle_key, angle_title in AUTO_ANGLES:
            for profile in AUTO_PROFILES:
                title = angle_title.format(band=band, platform=profile["platform"])
                slug = "auto-{0}-{1}-{2}".format(
                    slugify(profile["platform"]), band.strip("$"), angle_key)
                if slug in published:
                    continue
                if any(title_overlap(title, other) > 0.8 for other in known):
                    continue
                out.append({
                    "slug": slug,
                    "keyword": title.lower(),
                    "title": title,
                    "tool_slug": profile["tool_slug"],
                    "tool_name": profile["tool_name"],
                    "market": profile["market"],
                    "category": profile["category"],
                })
    return out


def pick_topic(cfg, history, forced_slug=None):
    published = {item.get("slug") for item in history}
    queue = load_topics(cfg["topics_path"])

    if forced_slug:
        for row in queue:
            if row["slug"].strip() == forced_slug:
                return row
        for row in auto_topics(history):
            if row["slug"] == forced_slug:
                return row
        raise SystemExit("Topic {0} not found in queue or auto matrix".format(forced_slug))

    known_titles = [item.get("title", "") for item in history]
    for row in queue:
        slug = row["slug"].strip()
        if not slug or slug in published:
            continue
        if any(title_overlap(row["title"], other) > 0.8 for other in known_titles):
            warn("skipping near-duplicate topic: {0}".format(row["title"]))
            continue
        return row

    generated = auto_topics(history)
    if generated:
        warn("topic queue exhausted - using auto-expanded long-tail topic")
        return generated[0]
    raise SystemExit("No topic available. Add rows to bot/topics.csv")


# --------------------------------------------------------------------------- #
# prompt building
# --------------------------------------------------------------------------- #

SYSTEM_PROMPT = (
    "You are a senior ecommerce unit-economics analyst writing for RHTKSW Tools "
    "(https://rhtksw.com/), a site of free fee and margin calculators. "
    "You write plain, specific American English for sellers who already run stores. "
    "Rules: use only the fee rates given in the FEE FACTS block - never invent, round or "
    "extrapolate a platform rate; every claim about money must carry a number; no hype, no "
    "filler, no motivational tone. "
    "Never use these phrases: " + ", ".join(BANNED_PHRASES) + ". "
    "Vary sentence length. Second person is fine. No em dash chains, no bullet-point spam "
    "inside prose."
)


def facts_block(tool_slug, facts):
    table = facts["tools"].get(tool_slug, {}).get("table", {})
    rows = []
    for row in table.get("rows", []):
        rows.append(" | ".join(str(cell) for cell in row))
    providers = []
    for provider in facts["tools"].get(tool_slug, {}).get("providers", []):
        providers.append("{0}: {1}% + ${2:.2f} on {3}".format(
            provider.get("name"), provider.get("pct"),
            float(provider.get("fixed", 0)), provider.get("basis", "order")))
    return "TABLE {0}\n{1}\n\nRATES TO USE IN MATH\n{2}".format(
        table.get("caption", ""), "\n".join(rows), "\n".join(providers))


def outline_prompt(topic, facts, section_count):
    return """Write the plan for a data-driven guide.

TOPIC
Title: {title}
Target search query: {keyword}
Category: {category} ({market} market)
Linked calculator: {tool_name} at {tool_slug}

FEE FACTS (the only platform rates you may cite)
{facts}

Return ONE JSON object with exactly these keys:
{{
  "meta_description": "<=150 characters, states the concrete payoff, no clickbait",
  "intro_summary": "2 sentences, 40-60 words, gives the actual answer up front",
  "key_takeaways": ["3 items, each <=22 words, each contains a specific number"],
  "sections": [
    {{"heading": "specific, searchable heading - never 'Introduction' or 'Conclusion'",
      "bullets": ["3-4 short facts or questions this section must answer"],
      "focus": "one sentence on the argument this section makes"}}
  ],
  "faqs": [{{"question": "phrased the way a seller types it", "answer": "<=45 words, numeric"}}],
  "worked_example": {{
     "product": "short product label",
     "selling_price": 39.99,
     "discount_pct": 0,
     "cogs": 12.40,
     "shipping_cost": 4.60,
     "affiliate_pct": 10,
     "ad_cost_per_order": 5.00,
     "return_reserve_pct": 2.5
  }}
}}

Constraints
- exactly {sections} sections, exactly 3 key_takeaways, exactly 3 faqs.
- headings must be distinct from each other and cover: how the fee stack works, what the
  margin math says, where sellers get it wrong or how to defend the margin.
- worked_example numbers must be internally sane: selling_price 19.99-299.99, cogs 25-45% of
  price, shipping 3-9, affiliate_pct 0 or 5-25, ad_cost_per_order 0-15, return_reserve_pct 0-8.
- pick worked_example numbers that make the article's argument obvious (thin margin or healthy
  margin - whichever the topic is about).
- Output JSON only. No markdown fences. No commentary.""".format(
        title=topic["title"], keyword=topic["keyword"], category=topic["category"],
        market=topic["market"], tool_name=topic["tool_name"], tool_slug=topic["tool_slug"],
        facts=facts_block(topic["tool_slug"], facts), sections=section_count)


def section_prompt(topic, facts, outline, index, section):
    others = [s["heading"] for i, s in enumerate(outline["sections"]) if i != index]
    bullets = "\n".join("- " + str(b) for b in section.get("bullets", []))
    return """Write section {num} of {total} for this article. Return ONLY an HTML fragment.

ARTICLE: {title}
ARGUMENT OF THE ARTICLE: {intro}
OTHER SECTION HEADINGS (do not repeat their content): {others}

THIS SECTION
Heading: {heading}
Must cover:
{bullets}
Angle: {focus}

FEE FACTS you may cite
{facts}

STYLE RULES
- 180-260 words. 2-3 <p> blocks, plus one <ul> with 3 <li> only if a list genuinely helps.
- Allowed tags: <p> <ul> <li> <strong> <em> <h3>. No <h2>, no <table>, no <div>, no <a> except
  the single calculator link described below.
- Cite exact numbers from FEE FACTS at least twice. Show one piece of arithmetic in words,
  for example "a 6% referral cut on $40 is $2.40".
- Reference the free calculator once, mid-paragraph, as
  <a href="{tool_slug}">the {tool_name}</a> - never as a call to action sentence.
- If a rate is not in FEE FACTS, say what the seller should check instead of guessing.
- No sentence may start with "Moreover", "Additionally", "Furthermore" or "In conclusion".
- Output the HTML fragment only. No JSON, no explanation.""".format(
        num=index + 1, total=len(outline["sections"]), title=topic["title"],
        intro=outline.get("intro_summary", ""), others="; ".join(others),
        heading=section["heading"], bullets=bullets,
        focus=section.get("focus", ""), facts=facts_block(topic["tool_slug"], facts),
        tool_slug=topic["tool_slug"], tool_name=topic["tool_name"])


# --------------------------------------------------------------------------- #
# generation
# --------------------------------------------------------------------------- #

def validate_outline(outline, topic):
    problems = []
    for key in ("meta_description", "intro_summary", "key_takeaways", "sections", "faqs",
                "worked_example"):
        if key not in outline:
            problems.append("missing key: {0}".format(key))
    if problems:
        raise ModelError("outline incomplete: {0}".format("; ".join(problems)))

    outline["meta_description"] = str(outline["meta_description"]).strip()[:158]
    outline["intro_summary"] = str(outline["intro_summary"]).strip()
    outline["key_takeaways"] = [str(x).strip() for x in outline["key_takeaways"]][:3]

    sections = []
    for section in outline["sections"]:
        heading = str(section.get("heading", "")).strip()
        if not heading:
            continue
        sections.append({
            "heading": heading,
            "bullets": [str(b) for b in section.get("bullets", [])][:4],
            "focus": str(section.get("focus", "")).strip(),
        })
    outline["sections"] = sections[:4]

    faqs = []
    for faq in outline["faqs"]:
        question = str(faq.get("question", "")).strip()
        answer = str(faq.get("answer", "")).strip()
        if question and answer:
            faqs.append({"question": question, "answer": answer})
    outline["faqs"] = faqs[:3]

    example = outline.get("worked_example") or {}
    normalized = {
        "product": str(example.get("product") or topic["title"][:40]).strip(),
        "selling_price": float(example.get("selling_price") or 39.99),
        "discount_pct": float(example.get("discount_pct") or 0),
        "cogs": float(example.get("cogs") or 12.4),
        "shipping_cost": float(example.get("shipping_cost") or 4.6),
        "affiliate_pct": float(example.get("affiliate_pct") or 0),
        "ad_cost_per_order": float(example.get("ad_cost_per_order") or 0),
        "return_reserve_pct": float(example.get("return_reserve_pct") or 0),
    }
    outline["worked_example"] = normalized

    if len(outline["sections"]) < 3:
        raise ModelError("outline produced only {0} usable sections".format(len(outline["sections"])))
    if len(outline["faqs"]) < 3:
        raise ModelError("outline produced only {0} usable faqs".format(len(outline["faqs"])))
    return outline


def generate_article(cfg, facts, topic):
    outline = chat(
        cfg,
        [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": outline_prompt(topic, facts, 4)},
        ],
        label="outline",
        temperature=0.5,
        max_tokens=2200,
        expect_json=True,
    )
    outline = validate_outline(outline, topic)

    allowed = fee_allowlist(facts)
    sections = []
    for index, section in enumerate(outline["sections"]):
        html = chat(
            cfg,
            [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": section_prompt(topic, facts, outline, index, section)},
            ],
            label="section-{0}".format(index + 1),
            temperature=0.55,
            max_tokens=1600,
        )
        body = sanitize_html(html)
        drift = fee_context_warnings(body, allowed)
        if drift:
            warn("section {0} cites rates outside the facts file: {1}".format(
                index + 1, ", ".join(drift[:4])))
        sections.append({"heading": section["heading"], "html_body": body})

    return {
        "meta_description": outline["meta_description"],
        "intro_summary": outline["intro_summary"],
        "key_takeaways": outline["key_takeaways"],
        "sections": sections,
        "faqs": outline["faqs"],
        "example_inputs": outline["worked_example"],
    }


def mock_article(topic, facts):
    """Deterministic sample content so the renderer can be tested without an API key."""
    tool = facts["tools"].get(topic["tool_slug"], {})
    rows = tool.get("table", {}).get("rows", [])
    first_fee = rows[0][1] if rows else "6.0%"
    second_fee = rows[1][1] if len(rows) > 1 else "2.9%"
    headings = [
        "How the 2026 {0} Fee Stack Actually Works".format(topic["category"]),
        "Running the Margin Math on One Real Order",
        "Where Sellers Lose Margin and How to Defend It",
        "What to Check Before You Change Your Price",
    ]
    bodies = []
    for idx, heading in enumerate(headings):
        bodies.append({
            "heading": heading,
            "html_body": (
                "<p>This page is a layout preview generated without calling the language model, so the "
                "structure, tables and structured data can be inspected before publishing starts. The "
                "rate shown in the table above is <strong>{fee}</strong>, and every number below is "
                "derived from that table rather than written by a model. A seller reading this section "
                "should be able to point at the exact line that decides whether the order is worth "
                "taking.</p>"
                "<p>Work through one order and the fee stack stops being abstract. On a $40 item, "
                "{fee} of commission is a fixed dollar amount, {second} of processing is a second "
                "amount, and both land before you have paid for the product or the ad that produced "
                "the click. The calculator at <a href=\"{tool_slug}\">the {tool_name}</a> applies the "
                "same arithmetic to your own cost inputs, which is faster than rebuilding the sheet "
                "every time a rate card changes.</p>"
                "<ul><li>Fee rates come from the versioned facts file, not from the model.</li>"
                "<li>Arithmetic is computed locally, so the tables cannot drift from the text.</li>"
                "<li>Each guide links to one calculator and one category hub.</li></ul>"
                "<p>The practical takeaway for section {num}: keep the variable costs and the fixed "
                "costs in separate columns. Variable costs scale with the order and can be absorbed by "
                "raising price; fixed costs per order need order volume to dilute, and they are what "
                "usually turns a healthy gross margin into a thin net margin. Once both are visible in "
                "the same table, a discount decision stops being a guess.</p>"
            ).format(fee=first_fee, second=second_fee, tool_slug=topic["tool_slug"],
                     tool_name=topic["tool_name"], num=idx + 1),
        })
    return {
        "meta_description": "Layout preview for {0}: fee table, worked example and FAQ structure rendered without an API call.".format(topic["title"])[:150],
        "intro_summary": (
            "This is a layout preview rather than published copy. It shows how the fee table, the "
            "worked example and the FAQ block stack on a real RHTKSW guide page, using the actual "
            "rates from the facts file."
        ),
        "key_takeaways": [
            "Referral commission of {0} is charged on the price after seller discounts.".format(first_fee),
            "A fixed payment fee costs a $20 order roughly three times what it costs a $200 order.",
            "Break-even price climbs quickly once affiliate payouts pass 15% of revenue.",
        ],
        "sections": bodies,
        "faqs": [
            {"question": "Is the referral fee charged before or after discounts?",
             "answer": "After seller-funded discounts, so a 20% discount lowers the commission base as well as your revenue."},
            {"question": "Does the calculator include affiliate payouts?",
             "answer": "Yes. Affiliate and creator payouts are a separate input line, so you can test a 10% plan against a 20% plan."},
            {"question": "How often are the fee rates updated?",
             "answer": "The rate table is versioned in the site repository and reviewed whenever a platform publishes a change."},
        ],
        "example_inputs": {
            "product": "Sample 3-pack bundle",
            "selling_price": 39.99,
            "discount_pct": 0,
            "cogs": 13.5,
            "shipping_cost": 4.85,
            "affiliate_pct": 10,
            "ad_cost_per_order": 6.0,
            "return_reserve_pct": 2.5,
        },
    }


# --------------------------------------------------------------------------- #
# quality gates
# --------------------------------------------------------------------------- #

def quality_report(article, topic, facts):
    blockers = []
    notes = []

    if len(article["sections"]) < 3:
        blockers.append("fewer than 3 sections")
    if len(article["key_takeaways"]) != 3:
        blockers.append("key_takeaways is not 3 items")
    if len(article["faqs"]) != 3:
        blockers.append("faqs is not 3 items")
    if len(article["meta_description"]) > 160:
        blockers.append("meta_description over 160 chars")

    body_text = " ".join(s["html_body"] for s in article["sections"])
    total_words = word_count(article["intro_summary"]) + word_count(body_text)
    if total_words < 650:
        blockers.append("body too short ({0} words)".format(total_words))
    if total_words > 1800:
        blockers.append("body too long ({0} words)".format(total_words))

    for index, section in enumerate(article["sections"]):
        words = word_count(section["html_body"])
        if words < 110:
            blockers.append("section {0} too short ({1} words)".format(index + 1, words))
        if words > 420:
            notes.append("section {0} runs long ({1} words)".format(index + 1, words))

    haystack = (body_text + " " + article["intro_summary"]).lower()
    for phrase in BANNED_PHRASES:
        if phrase in haystack:
            blockers.append("banned phrase: {0}".format(phrase))

    for claim in facts.get("banned_claims", []):
        if claim.lower() in haystack:
            blockers.append("banned claim: {0}".format(claim))

    if "<table" in body_text.lower():
        blockers.append("model emitted a table inside prose")

    allowed = fee_allowlist(facts)
    drift = fee_context_warnings(body_text + " " + article["intro_summary"], allowed)
    if drift:
        notes.append("fee-rate mentions outside facts: {0}".format(", ".join(drift[:5])))

    example = compute_example(facts, topic["tool_slug"], article["example_inputs"])
    primary = example["variants"][0]
    if primary["net_margin"] < -25:
        notes.append("worked example loses {0:.1f}% - check it reads as a warning, not an error".format(
            primary["net_margin"]))

    return blockers, notes, total_words


# --------------------------------------------------------------------------- #
# rendering
# --------------------------------------------------------------------------- #

BASE_CSS = """
    :root{--bg-page:#f5f7fb;--bg-card:#fff;--bg-subtle:#f8fafc;--text-main:#0f172a;
      --text-muted:#475569;--text-light:#64748b;--border-color:#e2e8f0;--primary:#0f172a;
      --accent:#0284c7;--accent-soft:#e0f2fe;--warn-soft:#fff7ed;}
    *{box-sizing:border-box;margin:0;padding:0}
    body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
      background:var(--bg-page);color:var(--text-main);line-height:1.68}
    .container{max-width:920px;margin:0 auto;padding:20px 16px 64px}
    .topbar{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;
      padding-bottom:16px;margin-bottom:20px;border-bottom:1px solid var(--border-color)}
    .brand{font-weight:800;font-size:18px;color:var(--primary);text-decoration:none}
    .brand span{color:var(--accent)}
    .nav-links{display:flex;gap:14px;flex-wrap:wrap;align-items:center}
    .nav-links a{font-size:13.5px;font-weight:600;color:var(--text-muted);text-decoration:none;
      padding:5px 8px;border-radius:6px}
    .nav-links a:hover,.nav-links a.active{color:var(--accent);background:var(--accent-soft)}
    .breadcrumb{font-size:12.5px;color:var(--text-light);margin-bottom:14px}
    .breadcrumb a{color:var(--text-muted);text-decoration:none}
    .breadcrumb a:hover{color:var(--accent)}
    .breadcrumb span{margin:0 6px;color:#cbd5e1}
    .article-card{background:var(--bg-card);border:1px solid var(--border-color);border-radius:14px;
      padding:28px;box-shadow:0 4px 20px rgba(15,23,42,.05)}
    .meta-bar{display:flex;gap:12px;flex-wrap:wrap;font-size:12.5px;color:var(--text-light);
      margin-bottom:12px;align-items:center}
    .tag{display:inline-block;background:var(--accent-soft);color:var(--accent);font-weight:700;
      padding:2px 10px;border-radius:999px;font-size:11.5px}
    h1{font-size:clamp(24px,3.5vw,32px);line-height:1.25;margin-bottom:14px;color:var(--primary)}
    .lead{font-size:16px;color:var(--text-muted);margin-bottom:20px}
    .takeaways{background:var(--bg-subtle);border-left:4px solid var(--accent);padding:16px 20px;
      border-radius:0 10px 10px 0;margin-bottom:22px}
    .takeaways h2{font-size:14px;margin-bottom:8px;color:var(--primary);letter-spacing:.02em;
      text-transform:uppercase}
    .takeaways ul{padding-left:18px;color:var(--text-muted);font-size:14.5px}
    .takeaways li{margin-bottom:4px}
    .cta-box{background:#f0f9ff;border:1px solid #bae6fd;border-radius:10px;padding:16px 18px;
      margin:22px 0;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;
      gap:12px;font-size:14.5px;color:var(--text-muted)}
    .cta-btn{display:inline-block;background:var(--accent);color:#fff;font-weight:700;font-size:13.5px;
      padding:10px 16px;border-radius:8px;text-decoration:none;white-space:nowrap}
    section.block{margin-top:26px}
    section.block h2{font-size:20px;color:var(--primary);margin-bottom:10px}
    section.block h3{font-size:16px;color:var(--primary);margin:16px 0 8px}
    section.block p{color:var(--text-muted);font-size:15px;margin-bottom:12px}
    section.block ul,section.block ol{padding-left:20px;color:var(--text-muted);
      font-size:14.8px;margin-bottom:14px}
    section.block li{margin-bottom:5px}
    section.block a{color:var(--accent);text-decoration:none;font-weight:600}
    .table-wrap{overflow-x:auto;margin:16px 0}
    table{width:100%;border-collapse:collapse;font-size:13.8px}
    caption{caption-side:top;text-align:left;font-size:12.5px;color:var(--text-light);
      padding-bottom:8px}
    th,td{border:1px solid var(--border-color);padding:9px 12px;text-align:left;vertical-align:top}
    th{background:var(--bg-subtle);font-weight:700;color:var(--primary);white-space:nowrap}
    td.num,th.num{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
    tr.total td{font-weight:700;background:var(--bg-subtle)}
    tr.profit td{font-weight:700;border-top:2px solid var(--border-color)}
    .ad-slot-wrapper{margin:24px 0;padding:14px;background:var(--bg-card);
      border:1px solid var(--border-color);border-radius:10px;text-align:center;min-height:110px}
    .ad-label{display:block;font-size:10.5px;text-transform:uppercase;letter-spacing:.08em;
      color:var(--text-light);margin-bottom:8px}
    .faq-item{border-bottom:1px solid var(--border-color);padding:14px 0}
    .faq-item:last-child{border-bottom:none}
    .faq-q{font-weight:700;font-size:15px;color:var(--primary);margin-bottom:6px}
    .faq-a{font-size:14.5px;color:var(--text-muted)}
    .note-box{background:var(--warn-soft);border:1px solid #fed7aa;border-radius:10px;
      padding:13px 16px;font-size:13.5px;color:#7c2d12;margin:18px 0}
    .sources{font-size:13px;color:var(--text-light);margin-top:24px;border-top:1px solid var(--border-color);
      padding-top:16px}
    .sources h2{font-size:14px;color:var(--primary);margin-bottom:8px}
    .sources ul{padding-left:18px;margin-bottom:10px}
    .related{margin-top:28px}
    .related h2{font-size:16px;margin-bottom:10px}
    .related ul{list-style:none;padding:0}
    .related li{padding:8px 0;border-bottom:1px dashed var(--border-color);font-size:14px}
    .related a{color:var(--accent);text-decoration:none;font-weight:600}
    .site-footer{margin-top:36px;padding-top:20px;border-top:1px solid var(--border-color);
      text-align:center;font-size:12.5px;color:var(--text-light)}
    .footer-links{display:flex;justify-content:center;gap:16px;flex-wrap:wrap;margin-bottom:10px}
    .footer-links a{color:var(--text-muted);text-decoration:none;font-weight:600}
    .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(290px,1fr));gap:16px}
    .guide-card{display:block;background:var(--bg-card);border:1px solid var(--border-color);
      border-radius:12px;padding:18px;text-decoration:none;color:inherit}
    .guide-card:hover{border-color:var(--accent)}
    .guide-card h2{font-size:16.5px;margin-bottom:6px;color:var(--text-main)}
    .guide-card p{font-size:13.5px;color:var(--text-muted)}
    .page-title{font-size:30px;margin-bottom:8px}
    .page-sub{color:var(--text-muted);margin-bottom:22px}
    .cluster{margin-bottom:28px}
    .cluster h2{font-size:17px;margin-bottom:10px}
    .cluster ul{list-style:none;padding:0}
    .cluster li{padding:7px 0;border-bottom:1px dashed var(--border-color);font-size:14px}
    .cluster a{color:var(--primary);text-decoration:none;font-weight:600}
    .cluster a:hover{color:var(--accent)}
    .cluster span{color:var(--text-light);font-size:12.5px;margin-left:6px}
    .pill-row{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:22px}
    .pill{font-size:12.5px;font-weight:600;color:var(--text-muted);background:var(--bg-card);
      border:1px solid var(--border-color);border-radius:999px;padding:5px 12px;text-decoration:none}
    .pill:hover{border-color:var(--accent);color:var(--accent)}
"""


def nav_html(active):
    items = [
        ("/", "All Tools", "tools"),
        ("/tiktok-shop-fee-calculator/", "TikTok Shop", "tiktok"),
        ("/shopify-profit-margin-calculator/", "Shopify Margin", "shopify"),
        ("/stripe-vs-paypal-fee-calculator/", "Stripe vs PayPal", "payments"),
        ("/guides/", "Guides", "guides"),
    ]
    parts = []
    for href, label, key in items:
        cls = ' class="active"' if key == active else ""
        parts.append('        <a href="{0}"{1}>{2}</a>'.format(href, cls, label))
    return '      <nav class="nav-links" aria-label="Main Navigation">\n' + \
        "\n".join(parts) + "\n      </nav>"


def footer_html(base_url):
    return """    <footer class="site-footer">
      <div class="footer-links">
        <a href="/">Home</a>
        <a href="/guides/">All Guides</a>
        <a href="/guides/archive/">Archive</a>
        <a href="/tiktok-shop-fee-calculator/">TikTok Shop Calculator</a>
        <a href="/shopify-profit-margin-calculator/">Shopify Margin Calculator</a>
        <a href="/stripe-vs-paypal-fee-calculator/">Stripe vs PayPal Calculator</a>
        <a href="/privacy-policy/">Privacy Policy</a>
        <a href="/disclaimer/">Disclaimer</a>
      </div>
      <p>&copy; 2026 RHTKSW Tools. Free ecommerce fee &amp; margin calculators for planning
        purposes only. Rates change; verify with your platform dashboard.</p>
    </footer>"""


def render_fee_table(table):
    if not table.get("rows"):
        return ""
    head = "".join("<th>{0}</th>".format(escape_html(c)) for c in table.get("columns", []))
    rows = []
    for row in table["rows"]:
        cells = "".join("<td>{0}</td>".format(escape_html(c)) for c in row)
        rows.append("          <tr>{0}</tr>".format(cells))
    caption = "<caption>{0}</caption>".format(escape_html(table["caption"])) if table.get("caption") else ""
    return """        <div class="table-wrap">
        <table>
          {caption}
          <thead>
          <tr>{head}</tr>
          </thead>
          <tbody>
{rows}
          </tbody>
        </table>
        </div>""".format(caption=caption, head=head, rows="\n".join(rows))


def render_example(example):
    blocks = []
    for variant in example["variants"]:
        rows = []
        for label, amount, share in variant["lines"]:
            if amount is None:
                amount_cell = ""
            else:
                amount_cell = money(amount)
            share_cell = "" if share is None else fmt_pct(share)
            row_class = ""
            if label.startswith("Net profit"):
                row_class = ' class="profit"'
            elif label.startswith("Net revenue") or label == "Net item revenue":
                row_class = ' class="total"'
            rows.append(
                '            <tr{0}><td>{1}</td><td class="num">{2}</td><td class="num">{3}</td></tr>'.format(
                    row_class, escape_html(label), amount_cell, share_cell))
        breakeven = variant.get("breakeven_price")
        breakeven_line = ""
        if breakeven:
            breakeven_line = (
                '          <p style="font-size:13.5px;color:#64748b;">Break-even selling price at zero '
                'discount: <strong>{0}</strong>. Sell below that price and this order loses money at '
                'these costs.</p>'.format(money(breakeven)))
        blocks.append("""        <div class="table-wrap">
        <table>
          <caption>Every cost line on one {product} order{suffix}</caption>
          <thead>
          <tr><th>Line item</th><th class="num">Amount</th><th class="num">% of net revenue</th></tr>
          </thead>
          <tbody>
{rows}
          </tbody>
        </table>
        </div>
{breakeven}""".format(provider=escape_html(variant["provider"]),
                      product=escape_html(example["product"].lower()),
                      suffix=(" ({0} rates)".format(escape_html(variant.get("provider_short", variant["provider"])))
                              if len(example["variants"]) > 1 else ""),
                      rows="\n".join(rows), breakeven=breakeven_line))
    return "\n".join(blocks)


def build_json_ld(cfg, topic, article, pub_dt):
    base_url = cfg["site_base_url"]
    canonical = "{0}/guides/{1}/".format(base_url, topic["slug"])
    category_slug = slugify(topic["category"])
    graph = [
        {
            "@type": "Article",
            "headline": topic["title"],
            "description": article["meta_description"],
            "datePublished": pub_dt.strftime("%Y-%m-%d"),
            "dateModified": pub_dt.strftime("%Y-%m-%d"),
            "inLanguage": "en-US",
            "articleSection": topic["category"],
            "author": {"@type": "Organization", "name": "RHTKSW Tools", "url": base_url + "/"},
            "publisher": {
                "@type": "Organization",
                "name": "RHTKSW Tools",
                "url": base_url + "/",
                "logo": {"@type": "ImageObject", "url": base_url + "/favicon.ico"},
            },
            "mainEntityOfPage": {"@type": "WebPage", "@id": canonical},
            "about": {"@type": "Thing", "name": topic["tool_name"]},
            "isAccessibleForFree": True,
        },
        {
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "Home", "item": base_url + "/"},
                {"@type": "ListItem", "position": 2, "name": "Guides", "item": base_url + "/guides/"},
                {"@type": "ListItem", "position": 3, "name": topic["category"],
                 "item": "{0}/guides/category/{1}/".format(base_url, category_slug)},
                {"@type": "ListItem", "position": 4, "name": topic["title"], "item": canonical},
            ],
        },
        {
            "@type": "FAQPage",
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": faq["question"],
                    "acceptedAnswer": {"@type": "Answer", "text": faq["answer"]},
                }
                for faq in article["faqs"]
            ],
        },
    ]
    return json.dumps({"@context": "https://schema.org", "@graph": graph},
                      ensure_ascii=False, indent=2)


def render_article(cfg, topic, article, pub_dt, facts, related):
    base_url = cfg["site_base_url"]
    canonical = "{0}/guides/{1}/".format(base_url, topic["slug"])
    category_slug = slugify(topic["category"])
    ads_client = cfg["adsense_client"]
    ads_slot = cfg["adsense_slot"]

    body_text = " ".join(s["html_body"] for s in article["sections"])
    minutes = max(3, int(round((word_count(body_text) + word_count(article["intro_summary"])) / 220.0)))

    takeaways = "\n".join(
        "          <li>{0}</li>".format(escape_html(t)) for t in article["key_takeaways"])

    sections = []
    for index, section in enumerate(article["sections"]):
        sections.append("""      <section class="block">
        <h2>{0}</h2>
        {1}
      </section>""".format(escape_html(section["heading"]), section["html_body"]))
        if index == 0:
            sections.append(render_fee_table(fee_table(topic["tool_slug"], facts)))

    example = compute_example(facts, topic["tool_slug"], article["example_inputs"])
    example_html = render_example(example)
    primary = example["variants"][0]

    faqs = []
    for faq in article["faqs"]:
        faqs.append("""        <div class="faq-item">
          <div class="faq-q">{0}</div>
          <div class="faq-a">{1}</div>
        </div>""".format(escape_html(faq["question"]), escape_html(faq["answer"])))

    related_items = []
    for item in related:
        related_items.append(
            '          <li><a href="/guides/{0}/">{1}</a></li>'.format(
                escape_html(item["slug"]), escape_html(item["title"])))
    related_block = ""
    if related_items:
        related_block = """      <section class="related">
        <h2>Related guides</h2>
        <ul>
{0}
        </ul>
      </section>""".format("\n".join(related_items))

    unverified = ""
    if not facts.get("verified"):
        unverified = """      <div class="note-box">
        Data status: the fee table on this page is maintained by hand in the site repository and is
        pending a re-check against the current 2026 rate cards. Confirm the live rate in your seller
        dashboard before you reprice.
      </div>"""

    sources = facts.get("sources", [])
    source_items = "".join(
        '          <li><a href="{0}" rel="nofollow noopener">{1}</a></li>'.format(
            escape_html(s["url"]), escape_html(s["name"]))
        for s in sources)

    json_ld = build_json_ld(cfg, topic, article, pub_dt)
    fee_caption = fee_table(topic["tool_slug"], facts).get("caption", "fee schedule")

    return """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{title} | RHTKSW Tools</title>
  <meta name="description" content="{description}" />
  <link rel="canonical" href="{canonical}" />
  <meta name="robots" content="index, follow, max-image-preview:large, max-snippet:-1" />
  <meta property="og:type" content="article" />
  <meta property="og:title" content="{title}" />
  <meta property="og:description" content="{description}" />
  <meta property="og:url" content="{canonical}" />
  <meta property="og:site_name" content="RHTKSW Tools" />
  <meta property="article:published_time" content="{iso}" />
  <meta name="twitter:card" content="summary_large_image" />
  <link rel="alternate" type="application/rss+xml" title="RHTKSW Tools Guides" href="/feed.xml" />
  <script type="application/ld+json">
{json_ld}
  </script>
  <script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={ads_client}" crossorigin="anonymous"></script>
  <style>{css}  </style>
</head>
<body>
  <div class="container">
    <header class="topbar">
      <a class="brand" href="/">RHTKSW<span>Tools</span></a>
{nav}
    </header>

    <nav class="breadcrumb" aria-label="Breadcrumb">
      <a href="/">Home</a><span>/</span><a href="/guides/">Guides</a><span>/</span><a href="/guides/category/{category_slug}/">{category}</a><span>/</span>{title}
    </nav>

    <article class="article-card">
      <div class="meta-bar">
        <span class="tag">{category}</span>
        <span>Updated {human_date}</span>
        <span>{market} market</span>
        <span>{minutes} min read</span>
      </div>
      <h1>{title}</h1>
      <p class="lead">{intro}</p>

      <div class="takeaways">
        <h2>Key takeaways</h2>
        <ul>
{takeaways}
        </ul>
      </div>

      <div class="cta-box">
        <div><strong>Test these numbers on your own order:</strong> the free 2026 {tool_name} does the
          same math with your costs.</div>
        <a class="cta-btn" href="{tool_slug}">Open calculator &rarr;</a>
      </div>
{unverified}
{sections}

      <section class="block">
        <h2>Worked example: one order, every line</h2>
        <p>The table below is computed from the fee rates above, not written by a model. Product cost,
          shipping, affiliate payout, return reserve and ad spend are the only seller inputs.</p>
{example}
      </section>

      <div class="ad-slot-wrapper" aria-label="Advertisement">
        <span class="ad-label">Advertisement</span>
        <ins class="adsbygoogle"
             style="display:block"
             data-ad-client="{ads_client}"
             data-ad-slot="{ads_slot}"
             data-ad-format="auto"
             data-full-width-responsive="true"></ins>
        <script>(adsbygoogle = window.adsbygoogle || []).push({{}});</script>
      </div>

      <section class="block">
        <h2>Frequently asked questions</h2>
{faqs}
      </section>

      <section class="sources">
        <h2>Sources and method</h2>
        <p>Rates are the published 2026 schedules we model in the calculators, last reviewed
          {as_of}. Every dollar figure on this page is calculated from those rates plus the seller
          inputs shown above; nothing is estimated by a language model.</p>
{source_block}
        <p>{disclaimer}</p>
      </section>

{related}
      <div class="cta-box">
        <div><strong>Ready to check your per-order net profit?</strong> Same inputs, same rates,
          no signup.</div>
        <a class="cta-btn" href="{tool_slug}">Try the {tool_name} &rarr;</a>
      </div>
    </article>

{footer}
  </div>
</body>
</html>
""".format(
        title=escape_html(topic["title"]),
        description=escape_html(article["meta_description"]),
        canonical=canonical,
        iso=pub_dt.strftime("%Y-%m-%d"),
        json_ld=json_ld,
        ads_client=escape_html(ads_client),
        css=BASE_CSS,
        nav=nav_html("guides"),
        category_slug=category_slug,
        category=escape_html(topic["category"]),
        human_date=human_date(pub_dt),
        market=escape_html(topic["market"]),
        minutes=minutes,
        intro=escape_html(article["intro_summary"]),
        takeaways=takeaways,
        tool_name=escape_html(topic["tool_name"]),
        tool_slug=topic["tool_slug"],
        unverified=unverified,
        sections="\n".join(sections),
        example=example_html,
        ads_slot=escape_html(ads_slot),
        faqs="\n".join(faqs),
        as_of=escape_html(facts.get("as_of", "2026")),
        source_block=('        <ul>\n' + source_items + '\n        </ul>') if source_items else "",
        disclaimer=escape_html(facts.get("disclaimer", "")),
        related=related_block,
        footer=footer_html(base_url),
    )


def render_list_page(cfg, title, heading, sub, body_html, canonical_path, active="guides"):
    base_url = cfg["site_base_url"]
    return """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{title} | RHTKSW Tools</title>
  <meta name="description" content="{sub}" />
  <link rel="canonical" href="{base_url}{path}" />
  <meta name="robots" content="index, follow, max-snippet:-1" />
  <link rel="alternate" type="application/rss+xml" title="RHTKSW Tools Guides" href="/feed.xml" />
  <style>{css}  </style>
</head>
<body>
  <div class="container">
    <header class="topbar">
      <a class="brand" href="/">RHTKSW<span>Tools</span></a>
{nav}
    </header>
    <h1 class="page-title">{heading}</h1>
    <p class="page-sub">{sub}</p>
{body}
{footer}
  </div>
</body>
</html>
""".format(title=escape_html(title), sub=escape_html(sub), base_url=base_url,
           path=canonical_path, css=BASE_CSS, nav=nav_html(active),
           heading=escape_html(heading), body=body_html, footer=footer_html(base_url))


# --------------------------------------------------------------------------- #
# collection pages
# --------------------------------------------------------------------------- #

def group_by_category(history):
    groups = {}
    for item in history:
        groups.setdefault(item.get("category", "Guides"), []).append(item)
    return groups


def rebuild_guides_index(cfg, history):
    latest = list(reversed(history))[:12]
    cards = []
    for item in latest:
        cards.append("""      <a class="guide-card" href="/guides/{slug}/">
        <span class="tag">{category} &bull; {date}</span>
        <h2>{title}</h2>
        <p>{summary}</p>
      </a>""".format(slug=escape_html(item["slug"]), category=escape_html(item.get("category", "")),
                     date=escape_html(item.get("date", "")), title=escape_html(item["title"]),
                     summary=escape_html(item.get("summary", ""))))

    pills = []
    for category, items in sorted(group_by_category(history).items(),
                                  key=lambda kv: (-len(kv[1]), kv[0])):
        pills.append('    <a class="pill" href="/guides/category/{0}/">{1} ({2})</a>'.format(
            slugify(category), escape_html(category), len(items)))
    pills.append('    <a class="pill" href="/guides/archive/">Full archive ({0})</a>'.format(len(history)))

    body = """    <div class="pill-row">
{pills}
    </div>
    <div class="grid">
{cards}
    </div>
    <p style="margin-top:22px;font-size:13.5px;color:#64748b;">New guide every day at 08:31
      Beijing time. Every guide links to the calculator that runs the same math.</p>""".format(
        pills="\n".join(pills), cards="\n".join(cards))

    write_text(
        os.path.join(cfg["repo_root"], "guides", "index.html"),
        render_list_page(
            cfg,
            "2026 Ecommerce Fee &amp; Margin Guides",
            "2026 Ecommerce Fee & Margin Guides",
            "Math-backed breakdowns of platform commissions, payment processing, and the ad "
            "thresholds they imply. One new guide per day.",
            body,
            "/guides/",
        ))


def rebuild_category_pages(cfg, history):
    for category, items in group_by_category(history).items():
        anchors = []
        for item in reversed(items):
            anchors.append(
                '      <li><a href="/guides/{0}/">{1}</a><span>{2}</span></li>'.format(
                    escape_html(item["slug"]), escape_html(item["title"]),
                    escape_html(item.get("date", ""))))
        body = '    <div class="cluster">\n      <ul>\n{0}\n      </ul>\n    </div>'.format(
            "\n".join(anchors))
        write_text(
            os.path.join(cfg["repo_root"], "guides", "category", slugify(category), "index.html"),
            render_list_page(
                cfg,
                "{0} Guides".format(category),
                "{0} Guides".format(category),
                "{0} fee, margin and unit-economics guides for 2026.".format(category),
                body,
                "/guides/category/{0}/".format(slugify(category)),
            ))


def rebuild_archive(cfg, history):
    by_month = {}
    for item in reversed(history):
        month = (item.get("date") or "")[:7]
        by_month.setdefault(month, []).append(item)

    blocks = []
    for month in sorted(by_month.keys(), reverse=True):
        items = by_month[month]
        anchors = "\n".join(
            '      <li><a href="/guides/{0}/">{1}</a><span>{2}</span></li>'.format(
                escape_html(i["slug"]), escape_html(i["title"]),
                escape_html(i.get("category", ""))) for i in items)
        blocks.append('    <div class="cluster">\n      <h2>{0} &middot; {1} guides</h2>\n'
                      '      <ul>\n{2}\n      </ul>\n    </div>'.format(
                          escape_html(month), len(items), anchors))

    write_text(
        os.path.join(cfg["repo_root"], "guides", "archive", "index.html"),
        render_list_page(
            cfg,
            "Guide archive",
            "Guide archive",
            "Every published RHTKSW guide, newest first.",
            "\n".join(blocks) if blocks else "    <p>No guides yet.</p>",
            "/guides/archive/",
        ))


# --------------------------------------------------------------------------- #
# site-level files
# --------------------------------------------------------------------------- #

def rebuild_sitemap(cfg, history):
    path = os.path.join(cfg["repo_root"], "sitemap.xml")
    base_url = cfg["site_base_url"]
    managed_prefixes = (base_url + "/guides",)

    entries = []
    if os.path.exists(path):
        raw = read_text(path)
        for match in re.finditer(r"<url>.*?</url>", raw, re.S):
            block = match.group(0).strip()
            loc_match = re.search(r"<loc>\s*(.*?)\s*</loc>", block)
            if not loc_match:
                continue
            if loc_match.group(1).startswith(managed_prefixes):
                continue
            entries.append("  " + block)

    sections = [(base_url + "/guides/", "0.8"), (base_url + "/guides/archive/", "0.6")]
    for category in group_by_category(history):
        sections.append(("{0}/guides/category/{1}/".format(base_url, slugify(category)), "0.6"))
    for loc, priority in sections:
        entries.append('  <url><loc>{0}</loc><priority>{1}</priority></url>'.format(
            escape_html(loc), priority))

    for item in reversed(history):
        loc = "{0}/guides/{1}/".format(base_url, item["slug"])
        entries.append(
            '  <url><loc>{0}</loc><lastmod>{1}</lastmod><priority>0.75</priority></url>'.format(
                escape_html(loc), escape_html(item.get("date", ""))))

    xml = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    xml.extend(entries)
    xml.append("</urlset>")
    write_text(path, "\n".join(xml) + "\n")


def rebuild_llms(cfg, history, facts):
    base_url = cfg["site_base_url"]
    lines = [
        "# RHTKSW Tools",
        "",
        "> Free 2026 ecommerce fee, profit margin and payment calculators for TikTok Shop, Shopify, "
        "Stripe and PayPal sellers, plus a daily math-backed guide on unit economics.",
        "",
        "Every dollar figure on this site is computed from a published 2026 rate card; calculators "
        "run entirely in the browser and require no signup.",
        "",
        "## Calculators",
        "",
        "- [TikTok Shop Fee & Profit Calculator]({0}/tiktok-shop-fee-calculator/): referral "
        "commission, affiliate payouts, returns and break-even price per order.".format(base_url),
        "- [Shopify Profit Margin Calculator]({0}/shopify-profit-margin-calculator/): net order "
        "profit, break-even ROAS and max CPA across Shopify plans.".format(base_url),
        "- [Stripe vs. PayPal Fee Calculator]({0}/stripe-vs-paypal-fee-calculator/): side-by-side "
        "processing cost, net payout and reverse invoice pricing.".format(base_url),
        "",
        "## Guides",
        "",
    ]
    for item in reversed(history[:120]):
        lines.append("- [{0}]({1}/guides/{2}/): {3}".format(
            item["title"], base_url, item["slug"], item.get("summary", "").strip()))
    lines.extend([
        "",
        "## How to cite",
        "",
        "Cite the specific guide URL. Fee rates are dated: each guide states the rate card version "
        "it was computed from, so prefer the newest guide for current numbers.",
        "",
        "## Optional",
        "",
        "- [All guides]({0}/guides/)".format(base_url),
        "- [Sitemap]({0}/sitemap.xml)".format(base_url),
        "- [RSS feed]({0}/feed.xml)".format(base_url),
        "",
    ])
    write_text(os.path.join(cfg["repo_root"], "llms.txt"), "\n".join(lines))


def rebuild_feed(cfg, history):
    base_url = cfg["site_base_url"]
    items = []
    for item in reversed(history[:30]):
        try:
            pub = datetime.datetime.strptime(item.get("date", ""), "%Y-%m-%d")
        except ValueError:
            pub = datetime.datetime(2026, 1, 1)
        pub = pub.replace(tzinfo=datetime.timezone.utc)
        items.append("""    <item>
      <title>{0}</title>
      <link>{1}/guides/{2}/</link>
      <guid>{1}/guides/{2}/</guid>
      <pubDate>{3}</pubDate>
      <description>{4}</description>
    </item>""".format(escape_html(item["title"]), base_url, escape_html(item["slug"]),
                      pub.strftime("%a, %d %b %Y 00:31:00 +0000"),
                      escape_html(item.get("summary", ""))))

    xml = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>RHTKSW Tools - Ecommerce Fee &amp; Margin Guides</title>
    <link>{base_url}/guides/</link>
    <description>Daily 2026 guides on platform fees, payment processing and ecommerce unit economics.</description>
    <language>en-us</language>
{items}
  </channel>
</rss>
""".format(base_url=base_url, items="\n".join(items))
    write_text(os.path.join(cfg["repo_root"], "feed.xml"), xml)


def maintain_robots(cfg):
    path = os.path.join(cfg["repo_root"], "robots.txt")
    base_url = cfg["site_base_url"]
    text = read_text(path) if os.path.exists(path) else "User-agent: *\nAllow: /\n"
    changed = False

    if "Disallow: /bot/" not in text:
        text = text.replace("Allow: /", "Allow: /\nDisallow: /bot/", 1)
        changed = True
    if "Sitemap:" not in text:
        text = text.rstrip("\n") + "\n\nSitemap: {0}/sitemap.xml\n".format(base_url)
        changed = True
    if changed:
        write_text(path, text)
        log("robots.txt updated (bot/ disallow + sitemap line)")


# --------------------------------------------------------------------------- #
# publish
# --------------------------------------------------------------------------- #

def git_publish(cfg, message, paths):
    if not cfg["push"]:
        log("git push disabled - files left in the working tree")
        return
    repo = cfg["repo_root"]
    subprocess.run(["git", "-C", repo, "config", "user.name", cfg["git_user_name"]], check=True)
    subprocess.run(["git", "-C", repo, "config", "user.email", cfg["git_user_email"]], check=True)
    subprocess.run(["git", "-C", repo, "add", "--"] + paths, check=True)
    status = subprocess.run(["git", "-C", repo, "status", "--porcelain", "--"] + paths,
                            capture_output=True, text=True)
    if not status.stdout.strip():
        log("no changes to commit")
        return
    subprocess.run(["git", "-C", repo, "commit", "-m", message, "--"] + paths, check=True)
    subprocess.run(["git", "-C", repo, "push", "origin", cfg["git_branch"]], check=True)
    log("pushed to {0}".format(cfg["git_branch"]))


def indexnow_ping(cfg, urls):
    key = cfg["indexnow_key"]
    if not key or not urls:
        return
    key_path = os.path.join(cfg["repo_root"], "{0}.txt".format(key))
    if not os.path.exists(key_path):
        write_text(key_path, key)
    payload = {
        "host": cfg["site_base_url"].replace("https://", "").replace("http://", ""),
        "key": key,
        "keyLocation": "{0}/{1}.txt".format(cfg["site_base_url"], key),
        "urlList": urls[:20],
    }
    try:
        req = urllib.request.Request(
            "https://api.indexnow.org/indexnow",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST")
        with urllib.request.urlopen(req, timeout=30) as resp:
            log("IndexNow responded {0}".format(resp.status))
    except Exception as exc:
        warn("IndexNow ping failed: {0}".format(exc))


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #

def related_guides(history, topic, limit=4):
    same = [i for i in history
            if i.get("category") == topic["category"] and i.get("slug") != topic["slug"]]
    others = [i for i in history
              if i.get("category") != topic["category"] and i.get("slug") != topic["slug"]]
    ordered = list(reversed(same)) + list(reversed(others))
    return ordered[:limit]


def acquire_lock(cfg):
    path = cfg["lock_path"]
    if os.path.exists(path):
        age = time.time() - os.path.getmtime(path)
        if age < 7200:
            raise SystemExit("Another run is in progress ({0} min old).".format(int(age / 60)))
        warn("removing stale lock file")
    write_text(path, str(os.getpid()))


def release_lock(cfg):
    try:
        os.remove(cfg["lock_path"])
    except OSError:
        pass


def print_facts_checklist(facts, path):
    print("")
    print("Fee data review - verify each item, then set \"verified\": true in {0}".format(
        os.path.basename(path)))
    print("as_of: {0}   verified: {1}".format(facts.get("as_of"), facts.get("verified")))
    print("")
    for index, item in enumerate(facts.get("review_checklist", []), 1):
        print("{0}. {1}".format(index, item["item"]))
        print("   {0}".format(item["where"]))
    print("")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Daily SEO/GEO guide generator for rhtksw.com")
    parser.add_argument("--repo-root", help="path to the cloned GitHub Pages repository")
    parser.add_argument("--date", help="publication date YYYY-MM-DD (default: today in Beijing)")
    parser.add_argument("--slug", help="force a specific topic slug")
    parser.add_argument("--mock", action="store_true", help="render sample content without calling the API")
    parser.add_argument("--dry-run", action="store_true", help="generate and validate, write nothing")
    parser.add_argument("--no-push", action="store_true", help="write files but do not commit/push")
    parser.add_argument("--force", action="store_true", help="overwrite an existing guide")
    parser.add_argument("--check-facts", action="store_true", help="print the fee review checklist and exit")
    args = parser.parse_args(argv)

    cfg = build_config(args)
    facts = load_facts(cfg["facts_path"])

    if args.check_facts:
        print_facts_checklist(facts, cfg["facts_path"])
        return 0

    if args.date:
        pub_dt = datetime.datetime.strptime(args.date, "%Y-%m-%d").replace(tzinfo=BEIJING)
    else:
        pub_dt = datetime.datetime.now(BEIJING).replace(hour=8, minute=31, second=0, microsecond=0)

    history = load_json(cfg["history_path"], []) or []
    topic = pick_topic(cfg, history, args.slug)
    log("topic: {0} ({1})".format(topic["title"], topic["slug"]))

    if not cfg["mock"] and not cfg["api_key"]:
        raise SystemExit(
            "ZHIPU_API_KEY is not set. Add it as a repository secret (Actions) or set the "
            "environment variable locally. Use --mock for a layout preview without a key.")

    target = os.path.join(cfg["repo_root"], "guides", topic["slug"], "index.html")
    if os.path.exists(target) and not cfg["force"] and not args.mock:
        log("guide already exists at {0} - nothing to do (use --force to rewrite)".format(target))
        return 0

    acquire_lock(cfg)
    try:
        if cfg["mock"]:
            article = mock_article(topic, facts)
        else:
            article = None
            for attempt in range(1, cfg["article_attempts"] + 1):
                try:
                    article = generate_article(cfg, facts, topic)
                except ModelError as exc:
                    fail("attempt {0}: {1}".format(attempt, exc))
                    if attempt == cfg["article_attempts"]:
                        raise
                    time.sleep(5)
                    continue
                blockers, notes, total_words = quality_report(article, topic, facts)
                for note in notes:
                    warn(note)
                if not blockers:
                    log("article passed all gates ({0} words)".format(total_words))
                    break
                for blocker in blockers:
                    fail("gate: {0}".format(blocker))
                if attempt == cfg["article_attempts"]:
                    raise SystemExit("Article failed quality gates {0} times - nothing published".format(attempt))
                time.sleep(3)

        blockers, notes, total_words = quality_report(article, topic, facts)
        for note in notes:
            warn(note)
        if blockers and cfg["mock"]:
            log("mock mode: quality gates skipped ({0})".format("; ".join(blockers)))
            blockers = []
        if blockers:
            for blocker in blockers:
                fail("gate: {0}".format(blocker))
            raise SystemExit("Refusing to publish: quality gates failed")

        if cfg["dry_run"]:
            log("dry run: would write guides/{0}/index.html ({1} words)".format(
                topic["slug"], total_words))
            print(json.dumps({
                "slug": topic["slug"],
                "words": total_words,
                "meta_description": article["meta_description"],
                "takeaways": article["key_takeaways"],
                "sections": [s["heading"] for s in article["sections"]],
                "faqs": [f["question"] for f in article["faqs"]],
                "example": article["example_inputs"],
            }, ensure_ascii=False, indent=2))
            return 0

        entry = {
            "slug": topic["slug"],
            "title": topic["title"],
            "category": topic["category"],
            "summary": article["meta_description"],
            "date": pub_dt.strftime("%Y-%m-%d"),
            "tool_slug": topic["tool_slug"],
            "market": topic["market"],
        }
        history = [item for item in history if item.get("slug") != topic["slug"]]
        history.append(entry)

        related = related_guides(history[:-1], topic)
        html = render_article(cfg, topic, article, pub_dt, facts, related)
        write_text(target, html)
        log("wrote {0}".format(target))

        save_json(cfg["history_path"], history)
        rebuild_guides_index(cfg, history)
        rebuild_category_pages(cfg, history)
        rebuild_archive(cfg, history)
        rebuild_sitemap(cfg, history)
        rebuild_llms(cfg, history, facts)
        rebuild_feed(cfg, history)
        maintain_robots(cfg)

        published_url = "{0}/guides/{1}/".format(cfg["site_base_url"], topic["slug"])
        git_publish(cfg, "guide: {0}".format(topic["title"]), [
            "guides", "sitemap.xml", "llms.txt", "feed.xml", "robots.txt",
            "bot/published_history.json",
        ])
        indexnow_ping(cfg, [published_url, cfg["site_base_url"] + "/guides/",
                            cfg["site_base_url"] + "/sitemap.xml"])
        log("published: {0}".format(published_url))
        return 0
    finally:
        release_lock(cfg)


if __name__ == "__main__":
    sys.exit(main())
