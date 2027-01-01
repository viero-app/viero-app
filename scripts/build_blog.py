#!/usr/bin/env python3
"""
Viero Static SEO + GEO Blog Builder (Zero external dependencies)
----------------------------------------------------------------
Reads Markdown posts from content/blog/*.md (YAML frontmatter + Markdown body)
and renders:
  - blog/<slug>.html  (Article + FAQPage + BreadcrumbList JSON-LD, Quick Answer, Related Guides)
  - blog/index.html   (blog index sorted newest-first)
  - robots.txt        (welcoming Googlebot + AI Search crawlers)
  - sitemap.xml       (full site + all blog articles with lastmod)
  - llms.txt          (structured GEO summary for ChatGPT / Perplexity / Claude / Gemini)
"""

from __future__ import annotations

import html
import json
import re
from datetime import date
from pathlib import Path
from typing import Any

SITE_DIR = Path(__file__).resolve().parent.parent
CONTENT_DIR = SITE_DIR / "content" / "blog"
BLOG_OUT_DIR = SITE_DIR / "blog"
FACTS_PATH = Path(__file__).resolve().parent / "viero_facts.json"

SCHEMA_CONTEXT = "https://" + "schema.org"
SITEMAP_XMLNS = "http://" + "www.sitemaps.org/schemas/sitemap/0.9"
GOATCOUNTER_JS = "https://gc.zgo.at/count.js"


def load_facts() -> dict[str, Any]:
    return json.loads(FACTS_PATH.read_text(encoding="utf-8"))


def parse_frontmatter(md_text: str) -> tuple[dict[str, Any], str]:
    """Parses YAML frontmatter (scalars, JSON arrays/objects, and list-of-dicts for faq)."""
    text = md_text.lstrip("\ufeff")
    if not text.startswith("---\n") and not text.startswith("---\r\n"):
        raise ValueError("Markdown file must start with --- frontmatter delimiter")
    parts = re.split(r"^---\s*$", text, maxsplit=2, flags=re.MULTILINE)
    if len(parts) < 3:
        raise ValueError("Closing --- frontmatter delimiter not found")
    fm_raw, body = parts[1].strip("\r\n"), parts[2].lstrip("\r\n")

    meta: dict[str, Any] = {}
    lines = fm_raw.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        if ":" not in line:
            i += 1
            continue
        key, raw_val = line.split(":", 1)
        key = key.strip()
        val = raw_val.strip()

        if val == "" and i + 1 < len(lines) and re.match(r"^\s*-\s+", lines[i + 1]):
            items: list[Any] = []
            i += 1
            while i < len(lines) and (lines[i].startswith("  ") or lines[i].lstrip().startswith("-")):
                cur = lines[i].strip()
                if cur.startswith("- "):
                    item_body = cur[2:].strip()
                    if ":" in item_body and not item_body.startswith('"') and not item_body.startswith("'"):
                        ik, iv = item_body.split(":", 1)
                        obj = {ik.strip(): _unquote(iv.strip())}
                        i += 1
                        while i < len(lines) and lines[i].startswith("    ") and not lines[i].strip().startswith("- "):
                            sub = lines[i].strip()
                            if ":" in sub:
                                sk, sv = sub.split(":", 1)
                                obj[sk.strip()] = _unquote(sv.strip())
                            i += 1
                        items.append(obj)
                        continue
                    else:
                        items.append(_unquote(item_body))
                i += 1
            meta[key] = items
            continue

        if (val.startswith("[") and val.endswith("]")) or (val.startswith("{") and val.endswith("}")):
            try:
                meta[key] = json.loads(val)
                i += 1
                continue
            except json.JSONDecodeError:
                pass

        meta[key] = _unquote(val)
        i += 1

    return meta, body


def _unquote(s: str) -> str:
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        inner = s[1:-1]
        if s[0] == '"':
            inner = inner.replace('\\"', '"').replace("\\n", "\n")
        return inner
    return s


def inline_md(text: str) -> str:
    """Converts inline markdown (links, bold, italic, code) to safe HTML."""
    escaped = html.escape(text, quote=False)
    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)

    def _link_repl(m: re.Match[str]) -> str:
        label = m.group(1)
        url = m.group(2).strip()
        safe_url = html.escape(url, quote=True)
        if url.startswith("http://") or url.startswith("https://"):
            if "viero-app.github.io" not in url:
                return f'<a href="{safe_url}" target="_blank" rel="noopener noreferrer">{label}</a>'
        return f'<a href="{safe_url}">{label}</a>'

    escaped = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", _link_repl, escaped)
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", escaped)
    return escaped


def markdown_to_html(md: str) -> str:
    """Clean Markdown -> HTML renderer supporting headings, paragraphs, lists, blockquotes, and GFM tables."""
    lines = md.splitlines()
    out: list[str] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue

        hm = re.match(r"^(#{2,4})\s+(.+)$", stripped)
        if hm:
            level = len(hm.group(1))
            out.append(f"<h{level}>{inline_md(hm.group(2).strip())}</h{level}>")
            i += 1
            continue

        if stripped.startswith("> "):
            bq_lines = []
            while i < n and lines[i].strip().startswith("> "):
                bq_lines.append(lines[i].strip()[2:])
                i += 1
            out.append(f"<blockquote><p>{inline_md(' '.join(bq_lines))}</p></blockquote>")
            continue

        if "|" in stripped and i + 1 < n and re.match(r"^\s*\|?[\s:-]+\|[\s|:-]+\s*$", lines[i + 1]):
            header_cells = [c.strip() for c in stripped.strip("|").split("|")]
            i += 2
            rows = []
            while i < n and "|" in lines[i].strip() and lines[i].strip():
                row_cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                rows.append(row_cells)
                i += 1
            th_html = "".join(f"<th>{inline_md(c)}</th>" for c in header_cells)
            body_html = ""
            for r in rows:
                tds = "".join(f"<td>{inline_md(c)}</td>" for c in r)
                body_html += f"<tr>{tds}</tr>"
            out.append(
                f'<div class="table-scroll"><table><thead><tr>{th_html}</tr></thead><tbody>{body_html}</tbody></table></div>'
            )
            continue

        if re.match(r"^[-*]\s+", stripped):
            items = []
            while i < n and re.match(r"^\s*[-*]\s+", lines[i]):
                items.append(re.sub(r"^\s*[-*]\s+", "", lines[i]).strip())
                i += 1
            li_html = "".join(f"<li>{inline_md(it)}</li>" for it in items)
            out.append(f"<ul>{li_html}</ul>")
            continue

        if re.match(r"^\d+\.\s+", stripped):
            items = []
            while i < n and re.match(r"^\s*\d+\.\s+", lines[i]):
                items.append(re.sub(r"^\s*\d+\.\s+", "", lines[i]).strip())
                i += 1
            li_html = "".join(f"<li>{inline_md(it)}</li>" for it in items)
            out.append(f"<ol>{li_html}</ol>")
            continue

        para_lines = [stripped]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if (
                not nxt
                or re.match(r"^(#{2,4})\s+", nxt)
                or nxt.startswith("> ")
                or re.match(r"^[-*]\s+", nxt)
                or re.match(r"^\d+\.\s+", nxt)
                or ("|" in nxt and i + 1 < n and re.match(r"^\s*\|?[\s:-]+\|[\s|:-]+\s*$", lines[i + 1]))
            ):
                break
            para_lines.append(nxt)
            i += 1
        out.append(f"<p>{inline_md(' '.join(para_lines))}</p>")

    return "\n".join(out)


def render_header(cta_url: str, cta_text: str, is_blog_root: bool = False) -> str:
    home_href = "../index.html"
    blog_href = "index.html"
    privacy_href = "../privacy.html"
    icon_href = "../assets/viero-icon.png"
    active_attr = ' style="color:var(--green);"' if is_blog_root else ""
    return f"""  <header class="site-header">
    <div class="container header-inner">
      <a class="brand" href="{home_href}">
        <img src="{icon_href}" alt="Viero app icon" />
        <span>Viero</span>
      </a>
      <nav class="nav-links" aria-label="Primary">
        <a href="{home_href}#how-it-works">How It Works</a>
        <a href="{home_href}#pricing">Pricing</a>
        <a href="{blog_href}"{active_attr}>Blog</a>
        <a href="{privacy_href}">Privacy</a>
      </nav>
      <div class="header-actions">
        <a class="header-cta" data-track="blog-header" href="{html.escape(cta_url, quote=True)}" target="_blank" rel="noopener noreferrer">
          {html.escape(cta_text)} &rarr;
        </a>
      </div>
    </div>
  </header>"""


def render_footer(support_email: str) -> str:
    return f"""  <footer class="site-footer">
    <div class="container footer-inner">
      <span>&copy; {date.today().year} Viero. Built for mindful screen time.</span>
      <div class="footer-links">
        <a href="../index.html">Home</a>
        <a href="index.html">Blog</a>
        <a href="../privacy.html">Privacy Policy</a>
        <a href="../terms.html">Terms of Service</a>
        <a href="mailto:{html.escape(support_email, quote=True)}">{html.escape(support_email)}</a>
      </div>
    </div>
  </footer>"""


def render_goatcounter(host: str) -> str:
    return f'  <script data-goatcounter="https://{host}/count" async src="{GOATCOUNTER_JS}"></script>'


def render_article_html(post: dict[str, Any], all_posts: list[dict[str, Any]], facts: dict[str, Any]) -> str:
    base = facts["site_base_url"].rstrip("/")
    slug = post["slug"]
    canonical = f"{base}/blog/{slug}.html"
    og_image = f"{base}/{facts['og_image_path'].lstrip('/')}"
    store = facts["store_status"]
    cta_url = store.get("cta_url") or facts["beta_signup_url"]
    cta_text = store.get("cta_text") or "Join Early Access"

    article_ld = {
        "@context": SCHEMA_CONTEXT,
        "@type": "Article",
        "headline": post["title"],
        "description": post["description"],
        "image": og_image,
        "datePublished": post["date"],
        "dateModified": post.get("updated") or post["date"],
        "author": {"@type": "Organization", "name": "Viero", "url": f"{base}/"},
        "publisher": {
            "@type": "Organization",
            "name": "Viero",
            "logo": {"@type": "ImageObject", "url": f"{base}/assets/viero-icon.png"},
        },
        "mainEntityOfPage": {"@type": "WebPage", "@id": canonical},
    }

    breadcrumb_ld = {
        "@context": SCHEMA_CONTEXT,
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Viero", "item": f"{base}/"},
            {"@type": "ListItem", "position": 2, "name": "Blog", "item": f"{base}/blog/"},
            {"@type": "ListItem", "position": 3, "name": post["title"], "item": canonical},
        ],
    }

    ld_blocks = [
        f'  <script type="application/ld+json">\n{json.dumps(article_ld, indent=2, ensure_ascii=False)}\n  </script>',
        f'  <script type="application/ld+json">\n{json.dumps(breadcrumb_ld, indent=2, ensure_ascii=False)}\n  </script>',
    ]

    faqs = post.get("faq") or []
    faq_html = ""
    if faqs:
        faq_ld = {
            "@context": SCHEMA_CONTEXT,
            "@type": "FAQPage",
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": item["q"],
                    "acceptedAnswer": {"@type": "Answer", "text": item["a"]},
                }
                for item in faqs
                if isinstance(item, dict) and item.get("q") and item.get("a")
            ],
        }
        ld_blocks.append(
            f'  <script type="application/ld+json">\n{json.dumps(faq_ld, indent=2, ensure_ascii=False)}\n  </script>'
        )
        details_items = []
        for idx, item in enumerate(faqs):
            if not isinstance(item, dict) or not item.get("q"):
                continue
            open_attr = " open" if idx == 0 else ""
            details_items.append(
                f"          <details{open_attr}>\n"
                f"            <summary>{html.escape(item['q'])}</summary>\n"
                f"            <p>{inline_md(item['a'])}</p>\n"
                f"          </details>"
            )
        faq_html = (
            '      <section class="article-faq" aria-label="Frequently Asked Questions">\n'
            "        <h2>Frequently Asked Questions</h2>\n"
            '        <div class="faq-list">\n'
            + "\n".join(details_items)
            + "\n        </div>\n      </section>"
        )

    related = [p for p in all_posts if p["slug"] != slug][:3]
    related_html = ""
    if related:
        cards = []
        for r in related:
            cards.append(
                f'          <a class="related-card" href="{html.escape(r["slug"], quote=True)}.html">\n'
                f'            <span>{html.escape(r["category"])}</span>\n'
                f'            <strong>{html.escape(r["title"])}</strong>\n'
                f"          </a>"
            )
        related_html = (
            '      <section class="related-section" aria-label="Related Guides">\n'
            "        <h2>More Screen Time &amp; Focus Guides</h2>\n"
            '        <div class="related-grid">\n'
            + "\n".join(cards)
            + "\n        </div>\n      </section>"
        )

    body_html = markdown_to_html(post["body"])
    quick_answer_html = ""
    if post.get("quick_answer"):
        quick_answer_html = (
            '      <div class="quick-answer">\n'
            '        <div class="quick-answer-label">Quick Answer &middot; TL;DR</div>\n'
            f'        <p>{inline_md(post["quick_answer"])}</p>\n'
            "      </div>"
        )

    return f"""<!DOCTYPE html>
<html lang="en" dir="ltr">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{html.escape(post["title"])} — Viero Blog</title>
  <meta name="description" content="{html.escape(post["description"], quote=True)}" />
  <link rel="canonical" href="{html.escape(canonical, quote=True)}" />
  <link rel="icon" type="image/png" href="../assets/viero-icon.png" />

  <meta property="og:type" content="article" />
  <meta property="og:url" content="{html.escape(canonical, quote=True)}" />
  <meta property="og:title" content="{html.escape(post["title"], quote=True)}" />
  <meta property="og:description" content="{html.escape(post["description"], quote=True)}" />
  <meta property="og:image" content="{html.escape(og_image, quote=True)}" />
  <meta property="article:published_time" content="{html.escape(post["date"], quote=True)}" />
  <meta name="twitter:card" content="summary_large_image" />
  <meta name="twitter:title" content="{html.escape(post["title"], quote=True)}" />
  <meta name="twitter:description" content="{html.escape(post["description"], quote=True)}" />
  <meta name="twitter:image" content="{html.escape(og_image, quote=True)}" />

  <link rel="stylesheet" href="../landing.css" />
  <link rel="stylesheet" href="blog.css" />
{chr(10).join(ld_blocks)}
</head>
<body>
{render_header(cta_url, "Join Beta", is_blog_root=False)}

  <main class="article-wrap">
    <nav class="breadcrumbs" aria-label="Breadcrumb">
      <a href="../index.html">Viero</a>
      <span>/</span>
      <a href="index.html">Blog</a>
      <span>/</span>
      <span>{html.escape(post["category"])}</span>
    </nav>

    <article>
      <header class="article-header">
        <span class="blog-badge">{html.escape(post["category"])}</span>
        <h1>{html.escape(post["title"])}</h1>
        <div class="article-meta">
          <span>Published {html.escape(post["date"])}</span>
          <span>&middot;</span>
          <span>{html.escape(post.get("reading_time", "5 min read"))}</span>
          <span>&middot;</span>
          <span>100% On-Device Privacy</span>
        </div>
      </header>

{quick_answer_html}

      <div class="article-body">
{body_html}
      </div>

{faq_html}

      <aside class="article-cta">
        <h3>Don't Just Block. Earn Your Screen Time.</h3>
        <p>Viero locks distracting apps by default and lets you earn minutes through daily steps, workouts, and Strict Focus sessions — with zero cloud accounts. Free up to 3 locked apps ({html.escape(store["current_stage"])}).</p>
        <div class="cta-group" style="margin-bottom:0;">
          <a class="btn btn-primary" data-track="blog-cta" href="{html.escape(cta_url, quote=True)}" target="_blank" rel="noopener noreferrer">{html.escape(cta_text)}</a>
          <a class="btn btn-secondary" href="../index.html">Explore Viero</a>
        </div>
      </aside>

{related_html}
    </article>
  </main>

{render_footer(facts["support_email"])}
{render_goatcounter(facts["goatcounter_host"])}
</body>
</html>
"""


def render_blog_index(posts: list[dict[str, Any]], facts: dict[str, Any]) -> str:
    base = facts["site_base_url"].rstrip("/")
    canonical = f"{base}/blog/"
    og_image = f"{base}/{facts['og_image_path'].lstrip('/')}"
    store = facts["store_status"]
    cta_url = store.get("cta_url") or facts["beta_signup_url"]

    cards = []
    for p in posts:
        cards.append(
            f'        <a class="blog-card" href="{html.escape(p["slug"], quote=True)}.html">\n'
            f'          <div class="blog-card-meta">\n'
            f'            <span class="blog-badge">{html.escape(p["category"])}</span>\n'
            f'            <span>{html.escape(p["date"])}</span>\n'
            f'            <span>&middot; {html.escape(p.get("reading_time", "5 min read"))}</span>\n'
            f"          </div>\n"
            f'          <h2>{html.escape(p["title"])}</h2>\n'
            f'          <p>{html.escape(p["description"])}</p>\n'
            f'          <span class="blog-card-link">Read guide &rarr;</span>\n'
            f"        </a>"
        )

    return f"""<!DOCTYPE html>
<html lang="en" dir="ltr">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Viero Blog — Mindful Screen Time, Focus &amp; App Blocker Guides</title>
  <meta name="description" content="Practical guides, comparisons, and privacy-first strategies to break doomscrolling and earn your screen time through movement and Strict Focus." />
  <link rel="canonical" href="{html.escape(canonical, quote=True)}" />
  <link rel="icon" type="image/png" href="../assets/viero-icon.png" />

  <meta property="og:type" content="website" />
  <meta property="og:url" content="{html.escape(canonical, quote=True)}" />
  <meta property="og:title" content="Viero Blog — Mindful Screen Time &amp; Focus Guides" />
  <meta property="og:description" content="Guides and honest comparisons on earn-and-spend screen time, Strict Focus, and on-device privacy." />
  <meta property="og:image" content="{html.escape(og_image, quote=True)}" />

  <link rel="stylesheet" href="../landing.css" />
  <link rel="stylesheet" href="blog.css" />
</head>
<body>
{render_header(cta_url, "Join Beta", is_blog_root=True)}

  <main>
    <section class="blog-hero">
      <div class="container">
        <div class="kicker"><span class="dot"></span><span>Viero Journal &middot; SEO &amp; Digital Wellbeing</span></div>
        <h1>Mindful Screen Time, <span>Earned.</span></h1>
        <p>Honest app comparisons, habit science, and practical guides for turning daily steps and phone-free focus into guilt-free screen time.</p>
      </div>
    </section>

    <section style="padding-top: 12px;">
      <div class="container">
        <div class="blog-grid">
{chr(10).join(cards)}
        </div>
      </div>
    </section>
  </main>

{render_footer(facts["support_email"])}
{render_goatcounter(facts["goatcounter_host"])}
</body>
</html>
"""


def write_robots(facts: dict[str, Any]) -> None:
    base = facts["site_base_url"].rstrip("/")
    sitemap_url = f"{base}/{facts['sitemap_path'].lstrip('/')}"
    robots = (
        "User-agent: *\n"
        "Allow: /\n\n"
        "# Welcome AI Search / GEO crawlers\n"
        "User-agent: GPTBot\nAllow: /\n\n"
        "User-agent: ChatGPT-User\nAllow: /\n\n"
        "User-agent: PerplexityBot\nAllow: /\n\n"
        "User-agent: ClaudeBot\nAllow: /\n\n"
        "User-agent: Google-Extended\nAllow: /\n\n"
        f"Sitemap: {sitemap_url}\n"
    )
    (SITE_DIR / "robots.txt").write_text(robots, encoding="utf-8")


def write_sitemap(posts: list[dict[str, Any]], facts: dict[str, Any]) -> None:
    base = facts["site_base_url"].rstrip("/")
    today = date.today().isoformat()
    latest_post_date = posts[0]["date"] if posts else today

    urls = [
        (f"{base}/", latest_post_date, "weekly", "1.0"),
        (f"{base}/blog/", latest_post_date, "weekly", "0.9"),
        (f"{base}/privacy.html", "2026-12-22", "monthly", "0.4"),
        (f"{base}/terms.html", "2026-12-22", "monthly", "0.4"),
    ]
    for p in posts:
        urls.append((f"{base}/blog/{p['slug']}.html", p.get("updated") or p["date"], "monthly", "0.8"))

    entries = []
    for loc, lastmod, freq, prio in urls:
        entries.append(
            "  <url>\n"
            f"    <loc>{html.escape(loc)}</loc>\n"
            f"    <lastmod>{html.escape(lastmod)}</lastmod>\n"
            f"    <changefreq>{freq}</changefreq>\n"
            f"    <priority>{prio}</priority>\n"
            "  </url>"
        )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<urlset xmlns="{SITEMAP_XMLNS}">\n'
        + "\n".join(entries)
        + "\n</urlset>\n"
    )
    (SITE_DIR / "sitemap.xml").write_text(xml, encoding="utf-8")


def write_llms_txt(posts: list[dict[str, Any]], facts: dict[str, Any]) -> None:
    base = facts["site_base_url"].rstrip("/")
    store = facts["store_status"]
    pricing = facts["pricing"]
    core = facts["core_model"]
    lines = [
        f"# {facts['app_name']} — {facts['tagline']}",
        "",
        f"> {facts['app_name']} is a privacy-first, 100% on-device screen time app for iOS and Android built on an Earn & Spend screen-time bank.",
        "",
        "## Core Product Facts",
        f"- **Website:** {base}/",
        f"- **Store Status:** {store['current_stage']} ({store['ios_status']}; {store['android_status']})",
        f"- **Early Access Signup:** {facts['beta_signup_url']}",
        f"- **Move & Train:** {core['move_and_train']}",
        f"- **Strict Focus:** {core['strict_focus']}",
        f"- **Mindful Unlock & Early Refund:** {core['mindful_unlock_and_refund']}",
        f"- **Privacy:** {facts['privacy']['processing']} Zero accounts, zero cloud sync, zero ad tracking.",
        f"- **Pricing:** Free tier ({pricing['free_tier']['price']}, up to 3 locked apps); Viero Pro ({pricing['pro_tier']['annual_price']} or {pricing['pro_tier']['monthly_price']}, {pricing['pro_tier']['free_trial']}, unlimited locked apps).",
        "",
        "## Key Pages",
        f"- [Homepage]({base}/): Product overview, pricing, screenshots, and FAQ.",
        f"- [Blog Index]({base}/blog/): Guides and comparisons on mindful screen time and focus.",
        f"- [Privacy Policy]({base}/privacy.html): 100% on-device data handling details.",
        f"- [Terms of Service]({base}/terms.html): Subscription and usage terms.",
        "",
        "## Published Blog Articles",
    ]
    for p in posts:
        qa = p.get("quick_answer") or p["description"]
        lines.append(f"- [{p['title']}]({base}/blog/{p['slug']}.html) ({p['date']}): {qa}")
    lines.append("")
    (SITE_DIR / "llms.txt").write_text("\n".join(lines), encoding="utf-8")


def sync_homepage_seo(facts: dict[str, Any]) -> None:
    """Injects up-to-date SoftwareApplication + FAQPage JSON-LD and absolute og:image into index.html."""
    index_path = SITE_DIR / "index.html"
    if not index_path.exists():
        return
    base = facts["site_base_url"].rstrip("/")
    og_image = f"{base}/{facts['og_image_path'].lstrip('/')}"
    raw = index_path.read_text(encoding="utf-8")

    raw = raw.replace('content="assets/og-banner.png"', f'content="{og_image}"')

    app_ld = {
        "@context": SCHEMA_CONTEXT,
        "@type": "SoftwareApplication",
        "name": facts["app_name"],
        "applicationCategory": "HealthApplication",
        "operatingSystem": "iOS, Android",
        "url": f"{base}/",
        "image": og_image,
        "description": (
            "Lock distracting apps and unlock them by walking, working out, or completing "
            "Strict Focus sessions. 100% on-device privacy with zero cloud accounts."
        ),
        "offers": [
            {"@type": "Offer", "name": "Viero Free", "price": "0", "priceCurrency": "USD"},
            {"@type": "Offer", "name": "Viero Pro (Annual)", "price": "29.99", "priceCurrency": "USD"},
        ],
    }
    faq_ld = {
        "@context": SCHEMA_CONTEXT,
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": "How does Viero protect my health and app data?",
                "acceptedAnswer": {
                    "@type": "Answer",
                    "text": "All health metrics (steps, workouts, active calories) and app-blocking rules stay strictly on your device. Viero requires zero cloud accounts and never sells or uploads user data.",
                },
            },
            {
                "@type": "Question",
                "name": "How does Viero earn-and-spend screen time work?",
                "acceptedAnswer": {
                    "@type": "Answer",
                    "text": "Distracting apps stay locked by default. You earn screen-time minutes via Move & Train (Apple HealthKit or Google Health Connect) or Strict Focus sessions, and locking back in early refunds unused minutes.",
                },
            },
            {
                "@type": "Question",
                "name": "How much does Viero cost?",
                "acceptedAnswer": {
                    "@type": "Answer",
                    "text": "Viero Free is $0 forever for up to 3 locked apps. Viero Pro is $29.99/year or $4.99/month with a 7-day free trial for unlimited locked apps and Strict Mode.",
                },
            },
        ],
    }

    block = (
        "<!-- VIERO_JSONLD_START -->\n"
        f'  <script type="application/ld+json">\n{json.dumps(app_ld, indent=2, ensure_ascii=False)}\n  </script>\n'
        f'  <script type="application/ld+json">\n{json.dumps(faq_ld, indent=2, ensure_ascii=False)}\n  </script>\n'
        "  <!-- VIERO_JSONLD_END -->"
    )
    updated = re.sub(
        r"<!-- VIERO_JSONLD_START -->.*?<!-- VIERO_JSONLD_END -->",
        block,
        raw,
        flags=re.DOTALL,
    )
    index_path.write_text(updated, encoding="utf-8")


def build_all() -> list[dict[str, Any]]:
    facts = load_facts()
    CONTENT_DIR.mkdir(parents=True, exist_ok=True)
    BLOG_OUT_DIR.mkdir(parents=True, exist_ok=True)

    posts: list[dict[str, Any]] = []
    for md_file in sorted(CONTENT_DIR.glob("*.md")):
        meta, body = parse_frontmatter(md_file.read_text(encoding="utf-8"))
        slug = meta.get("slug") or md_file.stem
        word_count = len(body.split())
        read_mins = max(3, round(word_count / 210))
        posts.append({
            "slug": slug,
            "title": meta["title"],
            "date": str(meta.get("date") or date.today().isoformat()),
            "updated": str(meta.get("updated") or meta.get("date") or date.today().isoformat()),
            "category": meta.get("category") or "Guides",
            "description": meta["description"],
            "quick_answer": meta.get("quick_answer", ""),
            "reading_time": meta.get("reading_time") or f"{read_mins} min read",
            "faq": meta.get("faq") or [],
            "body": body,
        })

    posts.sort(key=lambda p: (p["date"], p["slug"]), reverse=True)

    for post in posts:
        out_html = render_article_html(post, posts, facts)
        (BLOG_OUT_DIR / f"{post['slug']}.html").write_text(out_html, encoding="utf-8")

    (BLOG_OUT_DIR / "index.html").write_text(render_blog_index(posts, facts), encoding="utf-8")
    write_robots(facts)
    write_sitemap(posts, facts)
    write_llms_txt(posts, facts)
    sync_homepage_seo(facts)

    print(f"Built {len(posts)} blog post(s), blog/index.html, robots.txt, sitemap.xml, llms.txt, and homepage JSON-LD.")
    return posts


if __name__ == "__main__":
    build_all()
