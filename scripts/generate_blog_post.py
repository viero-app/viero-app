#!/usr/bin/env python3
"""
Viero Automated SEO + GEO Blog Generator (Gemini API Free Tier + Google Search Grounding)
-----------------------------------------------------------------------------------------
1. Loads strict product & store-status ground truth from scripts/viero_facts.json.
2. Reads existing content/blog/*.md posts for deduplication and 2-3 contextual internal links.
3. Picks the next queued topic from scripts/blog_topics.json (or generates a fresh one when exhausted).
4. Calls Gemini 2.5 Flash (Free Tier) with Google Search Grounding enabled to verify competitor facts.
5. Writes clean Markdown (content/blog/<slug>.md) for easy mobile PR review/editing, then runs build_blog.py
   to update blog/<slug>.html, blog/index.html, robots.txt, sitemap.xml, and llms.txt in one atomic step.
6. Optionally sends a readable Telegram preview (Title + Quick Answer + FAQ + PR link) to @viero_marketing_bot.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SITE_DIR = SCRIPT_DIR.parent
CONTENT_DIR = SITE_DIR / "content" / "blog"
FACTS_PATH = SCRIPT_DIR / "viero_facts.json"
TOPICS_PATH = SCRIPT_DIR / "blog_topics.json"

sys.path.insert(0, str(SCRIPT_DIR))
import build_blog  # noqa: E402

GEMINI_API_HOST = "generativelanguage.googleapis.com"
TELEGRAM_API_BASE = "https://api.telegram.org"


def load_existing_posts() -> list[dict[str, Any]]:
    posts = []
    if not CONTENT_DIR.exists():
        return posts
    for md_file in sorted(CONTENT_DIR.glob("*.md")):
        try:
            meta, _ = build_blog.parse_frontmatter(md_file.read_text(encoding="utf-8"))
            posts.append({
                "slug": meta.get("slug") or md_file.stem,
                "title": meta.get("title", md_file.stem),
                "description": meta.get("description", ""),
                "category": meta.get("category", "Guides"),
            })
        except Exception:
            continue
    return posts


def pick_topic(topics: list[dict[str, Any]], existing_slugs: set[str], requested_slug: str | None) -> dict[str, Any] | None:
    if requested_slug:
        for t in topics:
            if t["slug"] == requested_slug:
                return t
        return {
            "slug": requested_slug,
            "category": "Guides",
            "title_idea": requested_slug.replace("-", " ").title(),
            "target_keyword": requested_slug.replace("-", " "),
            "type": "guide",
            "competitors": [],
        }
    for t in topics:
        if t["slug"] not in existing_slugs:
            return t
    return None


def call_gemini(api_key: str, model: str, prompt: str, use_search_grounding: bool = True) -> dict[str, Any]:
    url = f"https://{GEMINI_API_HOST}/v1beta/models/{model}:generateContent?key={urllib.parse.quote(api_key)}"
    payload: dict[str, Any] = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.45,
            "maxOutputTokens": 6000,
        },
    }
    if use_search_grounding:
        payload["tools"] = [{"google_search": {}}]

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Gemini API HTTP {e.code}: {err}") from e


def extract_json_from_response(resp: dict[str, Any]) -> dict[str, Any]:
    candidates = resp.get("candidates") or []
    if not candidates:
        raise RuntimeError(f"Gemini returned no candidates: {resp}")
    parts = candidates[0].get("content", {}).get("parts", [])
    raw_text = "".join(p.get("text", "") for p in parts).strip()
    # Strip markdown code fences if present
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", raw_text, flags=re.DOTALL)
    json_str = fenced.group(1) if fenced else raw_text
    if not json_str.startswith("{"):
        start = json_str.find("{")
        end = json_str.rfind("}")
        if start != -1 and end != -1:
            json_str = json_str[start : end + 1]
    return json.loads(json_str)


def build_prompt(facts: dict[str, Any], topic: dict[str, Any] | None, existing_posts: list[dict[str, Any]]) -> str:
    existing_links_text = "\n".join(
        f'- [{p["title"]}]({p["slug"]}.html) — {p["description"]}'
        for p in existing_posts[:12]
    ) or "(No previous blog posts yet — link naturally to the Viero homepage via [Viero](../index.html).)"

    if topic:
        topic_block = json.dumps(topic, indent=2, ensure_ascii=False)
        topic_instruction = f"Write the article for this exact planned topic:\n{topic_block}"
    else:
        existing_slugs = [p["slug"] for p in existing_posts]
        topic_instruction = (
            "The initial topic queue is complete. Propose ONE fresh, high-intent SEO/GEO topic about "
            "mindful screen time, earn-and-spend habits, Strict Focus, or privacy-first app blockers "
            f"that does NOT duplicate any of these existing slugs: {json.dumps(existing_slugs)}."
        )

    return f"""You are a senior digital-wellbeing editor writing an authoritative, honest, SEO + GEO (AI Search) optimized blog post for Viero.

### STRICT FACTUAL GUARDRAILS (VIERO GROUND TRUTH)
{json.dumps(facts, indent=2, ensure_ascii=False)}

### CRITICAL RULES (NEVER VIOLATE)
1. **Store Status Accuracy:** Follow `store_status.strict_rule` strictly. Do NOT claim Viero is already publicly downloadable on the App Store or Google Play, and NEVER invent App Store or Google Play links. Always direct readers to join Early Access via `[Early Access Signup Form]({facts['beta_signup_url']})` or visit `[Viero](../index.html)`.
2. **Competitor Accuracy (Zero Hallucinated Prices):** Use Google Search Grounding to verify competitor facts (platforms, core mechanism, account requirement). NEVER invent or guess hard competitor prices if not confirmed by live search results—prefer architectural comparisons (e.g., hard lockout vs. Earn & Spend, cloud account vs. 100% on-device) or state "check current App Store/Play Store pricing" rather than risking outdated numbers.
3. **No Fake Proof:** Never invent download counts, App Store ratings, user testimonials, or unverified clinical percentages.
4. **GEO + SEO Structure:**
   - `quick_answer`: 45–65 words directly answering the core search query in plain, citable prose (ideal for Google AI Overviews, Perplexity, and ChatGPT).
   - `body_markdown`: 900–1,350 words of crisp, practical, non-fluffy English Markdown using `##` and `###` headings, bullet lists, at least one clean GFM comparison table (`| ... |`), and one short `>` blockquote takeaway. Do NOT include the H1 title or FAQ section in `body_markdown` (they are rendered separately from structured fields).
   - **Internal Links:** Naturally weave in 2–3 contextual Markdown links to existing Viero blog posts below (when available) using relative `.html` links (`[Anchor Text](slug.html)`), plus a link to `[Viero](../index.html)`.
   - `faq`: 4–5 genuinely useful Q&A pairs (1–3 sentences each) matching real search questions.

### EXISTING BLOG POSTS AVAILABLE FOR INTERNAL LINKING
{existing_links_text}

### TOPIC ASSIGNMENT
{topic_instruction}

### OUTPUT FORMAT
Return ONLY valid JSON (no commentary outside JSON) with this exact schema:
{{
  "slug": "kebab-case-url-slug",
  "title": "Compelling SEO Title (50-65 chars ideal)",
  "category": "Comparison | Digital Wellbeing | Focus & Productivity | Privacy & Security | Guides",
  "description": "Concise meta description (135-158 chars)",
  "quick_answer": "45-65 word direct, citable TL;DR answer",
  "body_markdown": "Full Markdown body starting with ## Heading...",
  "faq": [
    {{"q": "Question 1?", "a": "Clear factual answer 1."}},
    {{"q": "Question 2?", "a": "Clear factual answer 2."}},
    {{"q": "Question 3?", "a": "Clear factual answer 3."}},
    {{"q": "Question 4?", "a": "Clear factual answer 4."}}
  ]
}}
"""


def yaml_escape(s: str) -> str:
    clean = " ".join(s.replace("\r", " ").replace("\n", " ").split())
    return clean.replace("\\", "\\\\").replace('"', '\\"')


def format_markdown_file(article: dict[str, Any], pub_date: str) -> str:
    lines = [
        "---",
        f'title: "{yaml_escape(article["title"])}"',
        f'slug: "{yaml_escape(article["slug"])}"',
        f'date: "{pub_date}"',
        f'category: "{yaml_escape(article["category"])}"',
        f'description: "{yaml_escape(article["description"])}"',
        f'quick_answer: "{yaml_escape(article["quick_answer"])}"',
        "faq:",
    ]
    for item in article["faq"]:
        lines.append(f'  - q: "{yaml_escape(item["q"])}"')
        lines.append(f'    a: "{yaml_escape(item["a"])}"')
    lines.append("---")
    lines.append("")
    lines.append(article["body_markdown"].strip())
    lines.append("")
    return "\n".join(lines)


def validate_article(article: dict[str, Any], facts: dict[str, Any]) -> None:
    required = ["slug", "title", "category", "description", "quick_answer", "body_markdown", "faq"]
    for k in required:
        if not article.get(k):
            raise ValueError(f"Generated article missing required field: {k}")

    slug = re.sub(r"[^a-z0-9-]+", "-", article["slug"].lower()).strip("-")
    article["slug"] = slug

    words = len(article["body_markdown"].split())
    if words < 550:
        raise ValueError(f"Article too short ({words} words; minimum 550).")

    if not isinstance(article["faq"], list) or len(article["faq"]) < 3:
        raise ValueError("Article must include at least 3 FAQ entries.")

    # Guardrail: prevent accidental fake store URLs while in Early Access
    if not facts["store_status"].get("ios_store_url") and "apps.apple.com" in article["body_markdown"].lower():
        raise ValueError("Guardrail violation: invented Apple App Store link while store_status has no ios_store_url.")
    if not facts["store_status"].get("android_store_url") and "play.google.com/store/apps" in article["body_markdown"].lower():
        raise ValueError("Guardrail violation: invented Google Play link while store_status has no android_store_url.")


def send_telegram_pr_preview(summary: dict[str, Any], pr_url: str) -> None:
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not bot_token or not chat_id:
        print("Skipping Telegram notification (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set).")
        return

    faq_lines = []
    for idx, item in enumerate(summary.get("faq", [])[:4], 1):
        faq_lines.append(f"{idx}. {item['q']}\n   -> {item['a']}")
    faq_block = "\n".join(faq_lines)

    msg = (
        f"📝 Viero Blog Draft Ready (PR)\n\n"
        f"📌 {summary['title']}\n"
        f"🏷️ {summary['category']} · ~{summary['word_count']} words\n"
        f"📄 Markdown: {summary['md_rel_path']}\n\n"
        f"⚡ Quick Answer (GEO):\n{summary['quick_answer']}\n\n"
        f"❓ FAQ:\n{faq_block}\n\n"
        f"🔗 Review / Edit / Merge PR:\n{pr_url}"
    )
    if len(msg) > 4000:
        msg = msg[:3950] + f"\n...\n\n🔗 PR:\n{pr_url}"

    data = urllib.parse.urlencode({"chat_id": chat_id, "text": msg}).encode("utf-8")
    req = urllib.request.Request(
        f"{TELEGRAM_API_BASE}/bot{bot_token}/sendMessage",
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        res = json.loads(resp.read().decode("utf-8"))
        if not res.get("ok"):
            raise RuntimeError(f"Telegram sendMessage failed: {res}")
    print("Sent readable PR preview to Telegram.")


def discover_fallback_models(api_key: str, exclude: set[str]) -> list[str]:
    """Queries /v1beta/models for available generateContent flash/lite/gemma models."""
    url = f"https://{GEMINI_API_HOST}/v1beta/models?key={urllib.parse.quote(api_key)}"
    try:
        with urllib.request.urlopen(url, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return []
    candidates: list[str] = []
    for m in data.get("models", []):
        methods = m.get("supportedGenerationMethods") or []
        if "generateContent" not in methods:
            continue
        name = (m.get("name") or "").removeprefix("models/")
        if not name or name in exclude:
            continue
        low = name.lower()
        if any(bad in low for bad in ("embedding", "imagen", "veo", "tts", "audio", "robotics", "computer-use")):
            continue
        if "flash" in low or "gemma-3" in low:
            candidates.append(name)
    # Prefer newest flash-lite / flash models first
    candidates.sort(key=lambda n: ("lite" not in n.lower(), "gemma" in n.lower(), n), reverse=False)
    return candidates[:6]


def call_gemini_with_fallback(api_key: str, primary_model: str, prompt: str, use_grounding: bool) -> dict[str, Any]:
    attempts: list[tuple[str, bool]] = []
    if use_grounding:
        attempts.append((primary_model, True))
    attempts.append((primary_model, False))

    last_err: Exception | None = None
    tried_models: set[str] = {primary_model}

    for model, grounding in attempts:
        print(f"Generating post with {model} (grounding={grounding})...", flush=True)
        try:
            return call_gemini(api_key, model, prompt, use_search_grounding=grounding)
        except RuntimeError as e:
            last_err = e
            print(f"Attempt failed ({model}, grounding={grounding}): {e}", flush=True)

    # Dynamic Free-Tier model discovery fallback
    for alt_model in discover_fallback_models(api_key, tried_models):
        print(f"Trying discovered fallback model {alt_model} (grounding=False)...", flush=True)
        try:
            return call_gemini(api_key, alt_model, prompt, use_search_grounding=False)
        except RuntimeError as e:
            last_err = e
            print(f"Fallback failed ({alt_model}): {e}", flush=True)

    raise RuntimeError(f"All Gemini attempts failed. Last error: {last_err}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a new Viero SEO+GEO blog post via Gemini API.")
    parser.add_argument("--slug", help="Optional specific slug from blog_topics.json (or custom slug)")
    parser.add_argument("--model", default=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"), help="Gemini model ID")
    parser.add_argument("--no-grounding", action="store_true", help="Disable Google Search Grounding")
    parser.add_argument("--summary-out", help="Write JSON summary of generated post to this path")
    parser.add_argument("--notify-pr", help="Send Telegram preview using an existing --summary-out JSON and this PR URL")
    args = parser.parse_args()

    if args.notify_pr:
        if not args.summary_out or not Path(args.summary_out).exists():
            sys.exit("ERROR: --notify-pr requires --summary-out pointing to the summary JSON.")
        summary = json.loads(Path(args.summary_out).read_text(encoding="utf-8"))
        send_telegram_pr_preview(summary, args.notify_pr)
        return

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        sys.exit("ERROR: GEMINI_API_KEY environment variable is required.")

    facts = json.loads(FACTS_PATH.read_text(encoding="utf-8"))
    topics = json.loads(TOPICS_PATH.read_text(encoding="utf-8"))
    existing_posts = load_existing_posts()
    existing_slugs = {p["slug"] for p in existing_posts}

    topic = pick_topic(topics, existing_slugs, args.slug)
    prompt = build_prompt(facts, topic, existing_posts)

    resp = call_gemini_with_fallback(api_key, args.model, prompt, use_grounding=not args.no_grounding)
    article = extract_json_from_response(resp)
    if topic and topic.get("slug"):
        article["slug"] = topic["slug"]

    validate_article(article, facts)

    pub_date = date.today().isoformat()
    CONTENT_DIR.mkdir(parents=True, exist_ok=True)
    md_path = CONTENT_DIR / f"{article['slug']}.md"
    md_path.write_text(format_markdown_file(article, pub_date), encoding="utf-8")
    print(f"Wrote Markdown post: {md_path}")

    build_blog.build_all()

    summary = {
        "slug": article["slug"],
        "title": article["title"],
        "category": article["category"],
        "description": article["description"],
        "quick_answer": article["quick_answer"],
        "faq": article["faq"],
        "word_count": len(article["body_markdown"].split()),
        "md_rel_path": f"content/blog/{article['slug']}.md",
    }
    if args.summary_out:
        Path(args.summary_out).write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print("Done:", summary["slug"])


if __name__ == "__main__":
    main()
