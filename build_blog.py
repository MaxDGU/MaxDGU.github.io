#!/usr/bin/env python3
"""
Zero-dependency static blog builder for maxdgu.github.io.

Reads Markdown posts with YAML-style frontmatter from ./posts/ and emits:
  - writing/index.html         (editorial archive with year groups + tag filter)
  - writing/<slug>/index.html  (individual essay pages with optional KaTeX math)
  - writing/feed.xml           (RSS 2.0 feed)

Usage:
  python3 build_blog.py                   # build published posts
  python3 build_blog.py --include-drafts  # include draft: true posts
  python3 build_blog.py --serve           # build and serve locally on :8000
"""

from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import functools
import html
import http.server
import os
import re
import shutil
import socketserver
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple


SITE_TITLE = "Max Gupta"
SITE_URL = "https://maxdgu.github.io"
SITE_AUTHOR = "Max Gupta"
WRITING_SUBTITLE = "Essays, research notes, and dispatches"
WRITING_INTRO = "Some Musings from my MiNd"

FAVICON_HREF = (
    "data:image/svg+xml,%3Csvg%20xmlns='http://www.w3.org/2000/svg'%20"
    "viewBox='0%200%2016%2016'%3E%3Cellipse%20cx='7.2'%20cy='10'%20rx='4.6'%20"
    "ry='3.2'%20fill='%23B4834C'%20transform='rotate(-20%207.2%2010)'/%3E"
    "%3Cline%20x1='11.2'%20y1='9'%20x2='11.2'%20y2='1.6'%20stroke='%23B4834C'"
    "%20stroke-width='1.3'/%3E%3C/svg%3E"
)

KATEX_HEAD = """\
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.css" crossorigin="anonymous">
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.js" crossorigin="anonymous"></script>
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/contrib/auto-render.min.js" crossorigin="anonymous"
  onload="renderMathInElement(document.body,{delimiters:[{left:'$$',right:'$$',display:true},{left:'$',right:'$',display:false}],throwOnError:false});"></script>"""

READING_THEME_BOOT = """\
<script>
(function(){
  try{
    var t=localStorage.getItem("site-reading-theme-v1");
    if(t==="dark") document.documentElement.setAttribute("data-reading","dark");
  }catch(e){}
})();
</script>"""

READING_THEME_SCRIPT = """\
<script>
(function(){
  var btn=document.getElementById("theme-toggle");
  var lbl=document.getElementById("theme-label");
  if(!btn||!lbl) return;
  function sync(){
    var dark=document.documentElement.getAttribute("data-reading")==="dark";
    lbl.textContent=dark?"Paper":"Night";
    btn.setAttribute("aria-pressed",String(dark));
    btn.setAttribute("aria-label",dark?"Switch to warm paper theme":"Switch to dark reading theme");
  }
  btn.addEventListener("click",function(){
    var dark=document.documentElement.getAttribute("data-reading")==="dark";
    if(dark){
      document.documentElement.removeAttribute("data-reading");
      try{ localStorage.setItem("site-reading-theme-v1","paper"); }catch(e){}
    }else{
      document.documentElement.setAttribute("data-reading","dark");
      try{ localStorage.setItem("site-reading-theme-v1","dark"); }catch(e){}
    }
    sync();
  });
  sync();
})();
</script>"""


@dataclass
class Post:
    slug: str
    title: str
    date: dt.date
    subtitle: str = ""
    summary: str = ""
    originally: str = ""
    originally_url: str = ""
    tags: List[str] = field(default_factory=list)
    draft: bool = False
    math: bool = False
    body_md: str = ""
    body_html: str = ""
    word_count: int = 0
    read_minutes: int = 1
    source_path: Optional[Path] = None


def slugify(text: str) -> str:
    s = text.lower().strip()
    s = re.sub(r"[^a-z0-9\s-]", "", s)
    s = re.sub(r"[\s_-]+", "-", s).strip("-")
    return s or "section"


def parse_frontmatter(raw: str) -> Tuple[Dict[str, str], str]:
    raw = raw.lstrip("\ufeff")
    if not raw.startswith("---"):
        return {}, raw
    lines = raw.splitlines()
    end_idx = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end_idx = i
            break
    if end_idx is None:
        return {}, raw

    meta: Dict[str, str] = {}
    for line in lines[1:end_idx]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if ":" not in stripped:
            continue
        key, val = stripped.split(":", 1)
        key = key.strip().lower()
        val = val.strip()
        if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
            val = val[1:-1]
        meta[key] = val

    body = "\n".join(lines[end_idx + 1 :]).lstrip("\n")
    return meta, body


def parse_tags(raw: str) -> List[str]:
    if not raw:
        return []
    s = raw.strip()
    if s.startswith("[") and s.endswith("]"):
        s = s[1:-1]
    out: List[str] = []
    for part in s.split(","):
        t = part.strip().strip('"').strip("'")
        if t:
            out.append(t)
    return out


def parse_bool(raw: str) -> bool:
    return raw.strip().lower() in {"true", "yes", "1", "on"}


def parse_date(raw: str, fallback_name: str) -> dt.date:
    s = raw.strip()
    if s:
        try:
            return dt.date.fromisoformat(s[:10])
        except ValueError:
            pass
    m = re.match(r"(\d{4}-\d{2}-\d{2})", fallback_name)
    if m:
        return dt.date.fromisoformat(m.group(1))
    return dt.date.today()


def format_date_long(d: dt.date) -> str:
    return d.strftime("%b %d, %Y").replace(" 0", " ")


def format_date_short(d: dt.date) -> str:
    return d.strftime("%b %d").replace(" 0", " ")


def format_rfc2822(d: dt.date) -> str:
    dtm = dt.datetime(d.year, d.month, d.day, 12, 0, 0, tzinfo=dt.timezone.utc)
    return email.utils.format_datetime(dtm)


class MarkdownRenderer:
    """Clean, stdlib-only Markdown renderer supporting math, figures, and footnotes."""

    def __init__(self, asset_prefix: str = "../..") -> None:
        self.asset_prefix = asset_prefix.rstrip("/")
        self.has_math = False
        self.footnotes_defs: Dict[str, str] = {}
        self.footnote_order: List[str] = []
        self.heading_counts: Dict[str, int] = {}

    def _resolve_url(self, url: str) -> str:
        url = url.strip()
        if url.startswith(("http://", "https://", "mailto:", "#", "data:")):
            return url
        if url.startswith("/"):
            return f"{self.asset_prefix}{url}"
        return url

    def _render_inline(self, text: str) -> str:
        tokens: List[str] = []

        def stash(raw_html: str) -> str:
            idx = len(tokens)
            tokens.append(raw_html)
            return f"\x00TOK{idx}\x00"

        # 1. Inline code spans
        def repl_code(m: re.Match) -> str:
            return stash(f"<code>{html.escape(m.group(1))}</code>")

        text = re.sub(r"`([^`\n]+)`", repl_code, text)

        # 2. Display math inside a line $$...$$
        def repl_dmath(m: re.Match) -> str:
            self.has_math = True
            return stash(f'<span class="math-inline">$${html.escape(m.group(1))}$$</span>')

        text = re.sub(r"\$\$(.+?)\$\$", repl_dmath, text)

        # 3. Inline math $...$ (avoid matching currency like $5 or $100)
        def repl_imath(m: re.Match) -> str:
            inner = m.group(1)
            if not inner or inner[0].isspace() or inner[-1].isspace():
                return m.group(0)
            self.has_math = True
            return stash(f"${html.escape(inner)}$")

        text = re.sub(r"(?<!\\)\$(?!\s)([^$\n]+?)(?<!\s)\$", repl_imath, text)

        # 4. Inline images ![alt](url)
        def repl_img(m: re.Match) -> str:
            alt = html.escape(m.group(1), quote=True)
            src = html.escape(self._resolve_url(m.group(2)), quote=True)
            return stash(f'<img src="{src}" alt="{alt}" loading="lazy">')

        text = re.sub(r"!\[([^\]]*)\]\(([^)\s]+)\)", repl_img, text)

        # 5. Links [label](url)
        def repl_link(m: re.Match) -> str:
            label = self._render_inline(m.group(1))
            href = self._resolve_url(m.group(2))
            ext = href.startswith(("http://", "https://"))
            attrs = ' target="_blank" rel="noopener"' if ext else ""
            return stash(f'<a href="{html.escape(href, quote=True)}"{attrs}>{label}</a>')

        text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", repl_link, text)

        # 6. Footnote references [^id]
        def repl_fn(m: re.Match) -> str:
            fid = m.group(1)
            if fid in self.footnotes_defs:
                if fid not in self.footnote_order:
                    self.footnote_order.append(fid)
                num = self.footnote_order.index(fid) + 1
                return stash(
                    f'<sup class="fn-ref" id="fnref-{num}">'
                    f'<a href="#fn-{num}" aria-label="Footnote {num}">{num}</a></sup>'
                )
            return m.group(0)

        text = re.sub(r"\[\^([A-Za-z0-9_-]+)\]", repl_fn, text)

        # Escape remaining text
        text = html.escape(text, quote=False)

        # 7. Bold + italic, bold, italic, strikethrough
        text = re.sub(r"\*\*\*([^\*\n]+?)\*\*\*", r"<strong><em>\1</em></strong>", text)
        text = re.sub(r"\*\*([^\*\n]+?)\*\*", r"<strong>\1</strong>", text)
        text = re.sub(r"__([^_\n]+?)__", r"<strong>\1</strong>", text)
        text = re.sub(r"(?<!\*)\*([^\*\n]+?)\*(?!\*)", r"<em>\1</em>", text)
        text = re.sub(r"(?<!\w)_([^_\n]+?)_(?!\w)", r"<em>\1</em>", text)
        text = re.sub(r"~~([^~\n]+?)~~", r"<del>\1</del>", text)

        # Line breaks via trailing two spaces or backslash
        text = re.sub(r"\\\n", "<br>\n", text)
        text = re.sub(r"  \n", "<br>\n", text)

        # Restore stashed HTML tokens
        def restore(m: re.Match) -> str:
            return tokens[int(m.group(1))]

        return re.sub(r"\x00TOK(\d+)\x00", restore, text)

    def _heading_id(self, text: str) -> str:
        plain = re.sub(r"[*_`\[\]()]", "", text)
        base = slugify(plain)
        n = self.heading_counts.get(base, 0) + 1
        self.heading_counts[base] = n
        return base if n == 1 else f"{base}-{n}"

    def _extract_footnotes(self, md: str) -> str:
        lines = md.splitlines()
        out: List[str] = []
        i = 0
        while i < len(lines):
            m = re.match(r"^\[\^([A-Za-z0-9_-]+)\]:\s*(.*)$", lines[i])
            if m:
                fid = m.group(1)
                buf = [m.group(2)]
                i += 1
                while i < len(lines) and (lines[i].startswith("    ") or lines[i].startswith("\t")):
                    buf.append(lines[i].strip())
                    i += 1
                self.footnotes_defs[fid] = " ".join(buf).strip()
            else:
                out.append(lines[i])
                i += 1
        return "\n".join(out)

    def render(self, md: str) -> str:
        md = self._extract_footnotes(md)
        lines = md.splitlines()
        out: List[str] = []
        i = 0
        n = len(lines)

        while i < n:
            line = lines[i]
            stripped = line.strip()

            # Blank line
            if not stripped:
                i += 1
                continue

            # Fenced code block ```lang
            fence = re.match(r"^```([A-Za-z0-9_+-]*)\s*$", stripped)
            if fence:
                lang = fence.group(1)
                code_lines: List[str] = []
                i += 1
                while i < n and not lines[i].strip().startswith("```"):
                    code_lines.append(lines[i])
                    i += 1
                i += 1  # consume closing fence
                cls = f' class="language-{html.escape(lang)}"' if lang else ""
                out.append(f"<pre><code{cls}>{html.escape(chr(10).join(code_lines))}</code></pre>")
                continue

            # Display math block $$ ... $$
            if stripped.startswith("$$"):
                self.has_math = True
                if stripped.endswith("$$") and len(stripped) > 4:
                    math_body = stripped[2:-2].strip()
                    i += 1
                else:
                    math_lines: List[str] = []
                    rest = stripped[2:].strip()
                    if rest:
                        math_lines.append(rest)
                    i += 1
                    while i < n and not lines[i].strip().endswith("$$"):
                        math_lines.append(lines[i])
                        i += 1
                    if i < n:
                        tail = lines[i].strip()[:-2].strip()
                        if tail:
                            math_lines.append(tail)
                        i += 1
                    math_body = "\n".join(math_lines)
                out.append(f'<div class="math-block">$${html.escape(math_body)}$$</div>')
                continue

            # Horizontal rule
            if re.match(r"^(\*{3,}|-{3,}|_{3,})$", stripped):
                out.append("<hr>")
                i += 1
                continue

            # Headings ## ...
            hm = re.match(r"^(#{1,4})\s+(.*)$", stripped)
            if hm:
                level = min(4, max(2, len(hm.group(1))))
                htext = hm.group(2).strip()
                hid = self._heading_id(htext)
                out.append(f'<h{level} id="{hid}">{self._render_inline(htext)}</h{level}>')
                i += 1
                continue

            # Standalone figure ![caption](src) or ![alt](src "caption")
            fig_m = re.match(r'^!\[([^\]]*)\]\(([^)\s]+)(?:\s+"([^"]*)")?\)\s*$', stripped)
            if fig_m:
                alt_or_cap, raw_src, title_cap = fig_m.group(1), fig_m.group(2), fig_m.group(3)
                src = html.escape(self._resolve_url(raw_src), quote=True)
                caption_md = title_cap if title_cap is not None else alt_or_cap
                alt_plain = html.escape(re.sub(r"[*_`]", "", alt_or_cap or caption_md or ""), quote=True)
                if caption_md:
                    out.append(
                        f'<figure><img src="{src}" alt="{alt_plain}" loading="lazy">'
                        f"<figcaption>{self._render_inline(caption_md)}</figcaption></figure>"
                    )
                else:
                    out.append(f'<figure><img src="{src}" alt="{alt_plain}" loading="lazy"></figure>')
                i += 1
                continue

            # Blockquote
            if stripped.startswith(">"):
                q_lines: List[str] = []
                while i < n and lines[i].strip().startswith(">"):
                    q_lines.append(re.sub(r"^\s*>\s?", "", lines[i]))
                    i += 1
                sub = MarkdownRenderer(self.asset_prefix)
                sub.footnotes_defs = self.footnotes_defs
                sub.footnote_order = self.footnote_order
                inner_html = sub.render("\n".join(q_lines))
                self.has_math = self.has_math or sub.has_math
                out.append(f"<blockquote>{inner_html}</blockquote>")
                continue

            # Unordered list
            if re.match(r"^[-*+]\s+", stripped):
                items: List[str] = []
                while i < n and re.match(r"^\s*[-*+]\s+", lines[i]):
                    item_lines = [re.sub(r"^\s*[-*+]\s+", "", lines[i])]
                    i += 1
                    while i < n and lines[i].strip() and not re.match(r"^\s*([-*+]|\d+\.)\s+", lines[i]):
                        if lines[i].startswith(("  ", "\t")):
                            item_lines.append(lines[i].strip())
                            i += 1
                        else:
                            break
                    items.append(f"<li>{self._render_inline(' '.join(item_lines))}</li>")
                out.append("<ul>\n" + "\n".join(items) + "\n</ul>")
                continue

            # Ordered list
            if re.match(r"^\d+\.\s+", stripped):
                items = []
                while i < n and re.match(r"^\s*\d+\.\s+", lines[i]):
                    item_lines = [re.sub(r"^\s*\d+\.\s+", "", lines[i])]
                    i += 1
                    while i < n and lines[i].strip() and not re.match(r"^\s*([-*+]|\d+\.)\s+", lines[i]):
                        if lines[i].startswith(("  ", "\t")):
                            item_lines.append(lines[i].strip())
                            i += 1
                        else:
                            break
                    items.append(f"<li>{self._render_inline(' '.join(item_lines))}</li>")
                out.append("<ol>\n" + "\n".join(items) + "\n</ol>")
                continue

            # Raw HTML block passthrough (e.g., <figure>, <div>, <details>, <iframe>)
            m_html = re.match(r"^<(figure|div|aside|details|iframe|table|section)\b", stripped)
            if m_html:
                tag = m_html.group(1)
                open_re = re.compile(rf"<{tag}\b(?![^>]*/>)", re.I)
                close_re = re.compile(rf"</{tag}\s*>", re.I)
                html_lines = [line]
                depth = len(open_re.findall(line)) - len(close_re.findall(line))
                i += 1
                if depth > 0:
                    while i < n and depth > 0:
                        cur = lines[i]
                        html_lines.append(cur)
                        depth += len(open_re.findall(cur)) - len(close_re.findall(cur))
                        i += 1
                else:
                    while i < n and lines[i].strip():
                        html_lines.append(lines[i])
                        i += 1
                out.append("\n".join(html_lines))
                continue

            # Paragraph
            para_lines = [line]
            i += 1
            while i < n:
                nxt = lines[i].strip()
                if (
                    not nxt
                    or nxt.startswith(("```", "$$", ">", "#"))
                    or re.match(r"^(\*{3,}|-{3,}|_{3,})$", nxt)
                    or re.match(r"^[-*+]\s+", nxt)
                    or re.match(r"^\d+\.\s+", nxt)
                    or re.match(r"^!\[[^\]]*\]\([^)\s]+", nxt)
                ):
                    break
                para_lines.append(lines[i])
                i += 1
            out.append(f"<p>{self._render_inline(chr(10).join(para_lines))}</p>")

        # Append footnotes section if any were referenced
        if self.footnote_order:
            fn_items: List[str] = []
            for idx, fid in enumerate(self.footnote_order, start=1):
                body = self._render_inline(self.footnotes_defs[fid])
                fn_items.append(
                    f'<li id="fn-{idx}">{body} '
                    f'<a class="fn-back" href="#fnref-{idx}" aria-label="Back to text">&hookleftarrow;</a></li>'
                )
            out.append(
                '<section class="footnotes" aria-label="Footnotes">\n'
                "<h2>Notes</h2>\n<ol>\n" + "\n".join(fn_items) + "\n</ol>\n</section>"
            )

        return "\n".join(out)


def extract_excerpt(body_md: str, max_chars: int = 210) -> str:
    for block in re.split(r"\n\s*\n", body_md):
        s = block.strip()
        if not s or s.startswith(("#", "!", ">", "```", "$$", "[^", "<")):
            continue
        s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
        s = re.sub(r"[*_`~]", "", s)
        s = re.sub(r"\s+", " ", s).strip()
        if len(s) > max_chars:
            cut = s[:max_chars].rsplit(" ", 1)[0]
            return cut.rstrip(",.;:") + "…"
        return s
    return ""


def load_posts(posts_dir: Path, include_drafts: bool = False) -> List[Post]:
    posts: List[Post] = []
    if not posts_dir.exists():
        return posts

    for path in sorted(posts_dir.glob("*.md")):
        if path.name.startswith("_"):
            continue
        raw = path.read_text(encoding="utf-8")
        meta, body = parse_frontmatter(raw)
        is_draft = parse_bool(meta.get("draft", ""))
        if is_draft and not include_drafts:
            continue

        title = meta.get("title") or path.stem
        date = parse_date(meta.get("date", ""), path.stem)
        default_slug = re.sub(r"^\d{4}-\d{2}-\d{2}-", "", path.stem)
        slug = slugify(meta.get("slug") or default_slug)

        renderer = MarkdownRenderer(asset_prefix="../..")
        body_html = renderer.render(body)
        body_for_wc = re.sub(r"<details\b.*?</details>", " ", body_html, flags=re.S | re.I)
        plain_words = re.findall(r"\b[\w'-]+\b", re.sub(r"<[^>]+>", " ", body_for_wc))
        word_count = len(plain_words)
        read_minutes = max(1, round(word_count / 220))

        summary = meta.get("summary") or meta.get("subtitle") or extract_excerpt(body)
        post = Post(
            slug=slug,
            title=title,
            date=date,
            subtitle=meta.get("subtitle", ""),
            summary=summary,
            originally=meta.get("originally", ""),
            originally_url=meta.get("originally_url", ""),
            tags=parse_tags(meta.get("tags", "")),
            draft=is_draft,
            math=parse_bool(meta.get("math", "")) or renderer.has_math,
            body_md=body,
            body_html=body_html,
            word_count=word_count,
            read_minutes=read_minutes,
            source_path=path,
        )
        posts.append(post)

    posts.sort(key=lambda p: (p.date, p.slug), reverse=True)
    return posts


def corner_controls_html(arts_href: str) -> str:
    return f"""\
<div class="corner-controls">
  <button id="theme-toggle" class="pill-ctl" type="button" aria-pressed="false" aria-label="Switch to dark reading theme">
    <span class="theme-dot" aria-hidden="true"></span><span id="theme-label">Night</span>
  </button>
  <a class="pill-ctl" href="{arts_href}" aria-label="Switch to the arts field">
    <span class="tog-dot" aria-hidden="true"></span><span>Arts</span>
  </a>
</div>"""


def nav_html(root_prefix: str, active: str) -> str:
    home_cls = ' class="active"' if active == "home" else ""
    writing_cls = ' class="active"' if active == "writing" else ""
    return f"""\
<nav class="site-nav" aria-label="Primary">
  <a href="{root_prefix}/#home"{home_cls}>Home</a>
  <a href="{root_prefix}/#news">News</a>
  <a href="{root_prefix}/#publications">Papers</a>
  <a href="{root_prefix}/writing/"{writing_cls}>Writing</a>
</nav>"""


def render_archive_page(posts: List[Post]) -> str:
    all_tags = sorted({t for p in posts for t in p.tags})
    tag_bar_html = ""
    if len(all_tags) > 1:
        buttons = ['<button class="tag-btn active" type="button" data-tag="all">All</button>']
        for tag in all_tags:
            buttons.append(
                f'<button class="tag-btn" type="button" data-tag="{html.escape(tag.lower(), quote=True)}">'
                f"{html.escape(tag)}</button>"
            )
        tag_bar_html = f'<div class="tag-bar" role="group" aria-label="Filter by topic">{"".join(buttons)}</div>'

    by_year: Dict[int, List[Post]] = {}
    for p in posts:
        by_year.setdefault(p.date.year, []).append(p)

    sections: List[str] = []
    for year in sorted(by_year.keys(), reverse=True):
        items: List[str] = []
        for p in by_year[year]:
            tags_attr = " ".join(t.lower() for t in p.tags)
            tag_spans = ""
            if p.tags:
                joined = " &middot; ".join(html.escape(t) for t in p.tags)
                tag_spans = f'<span class="meta-sep">/</span><span class="tag-label">{joined}</span>'
            draft_badge = ' <span class="tag-label">[draft]</span>' if p.draft else ""
            excerpt_html = (
                f'<p class="post-excerpt">{html.escape(p.summary)}</p>' if p.summary else ""
            )
            items.append(
                f"""\
    <li class="post-item" data-tags="{html.escape(tags_attr, quote=True)}">
      <div class="post-meta">
        <time datetime="{p.date.isoformat()}">{format_date_short(p.date)}</time>
        <span class="meta-sep">&middot;</span>
        <span>{p.read_minutes} min read</span>
        {tag_spans}{draft_badge}
      </div>
      <h3 class="post-title"><a href="./{p.slug}/">{html.escape(p.title)}</a></h3>
      {excerpt_html}
    </li>"""
            )
        sections.append(
            f"""\
  <section class="year-group" data-year="{year}">
    <h2 class="year-heading">{year}</h2>
    <ol class="post-list">
{chr(10).join(items)}
    </ol>
  </section>"""
        )

    filter_script = ""
    if len(all_tags) > 1:
        filter_script = """\
<script>
(function(){
  var btns=document.querySelectorAll(".tag-btn");
  var items=document.querySelectorAll(".post-item");
  var groups=document.querySelectorAll(".year-group");
  btns.forEach(function(btn){
    btn.addEventListener("click",function(){
      var chosen=btn.getAttribute("data-tag");
      btns.forEach(function(b){ b.classList.toggle("active",b===btn); });
      items.forEach(function(item){
        var tags=(item.getAttribute("data-tags")||"").split(/\\s+/);
        item.hidden=!(chosen==="all"||tags.indexOf(chosen)>=0);
      });
      groups.forEach(function(g){
        var visible=g.querySelectorAll(".post-item:not([hidden])").length;
        g.hidden=(visible===0);
      });
    });
  });
})();
</script>"""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Writing — {SITE_TITLE}</title>
<meta name="description" content="Essays and research notes by {SITE_TITLE}.">
<meta property="og:title" content="Writing — {SITE_TITLE}">
<meta property="og:description" content="{html.escape(WRITING_INTRO, quote=True)}">
<meta property="og:type" content="website">
<link rel="icon" href="{FAVICON_HREF}">
<link rel="alternate" type="application/rss+xml" title="{SITE_TITLE} — Writing" href="./feed.xml">
{READING_THEME_BOOT}
<link rel="stylesheet" href="../assets/css/editorial.css">
</head>
<body>
{corner_controls_html("../#arts")}

<main class="page">
  {nav_html("..", active="writing")}

  <header class="pg-head">
    <h1>Writing</h1>
    <p class="sub">{html.escape(WRITING_SUBTITLE)}</p>
    <p class="intro">{html.escape(WRITING_INTRO)}</p>
    {tag_bar_html}
  </header>

{chr(10).join(sections)}

  <footer class="site-foot">
    <span>Cambridge, Massachusetts.</span>
    <span><a href="./feed.xml">RSS Feed</a> &middot; <a href="../">Home</a></span>
  </footer>
</main>
{READING_THEME_SCRIPT}
{filter_script}
</body>
</html>
"""


def render_post_page(post: Post, prev_post: Optional[Post], next_post: Optional[Post]) -> str:
    katex_block = f"\n{KATEX_HEAD}" if post.math else ""
    subtitle_html = (
        f'<p class="article-subtitle">{html.escape(post.subtitle)}</p>'
        if post.subtitle
        else ""
    )
    origin_html = ""
    if post.originally:
        if post.originally_url:
            origin_html = (
                f'<p class="article-origin">Originally published on '
                f'<a href="{html.escape(post.originally_url, quote=True)}" target="_blank" rel="noopener">'
                f"{html.escape(post.originally)}</a>.</p>"
            )
        else:
            origin_html = f'<p class="article-origin">{html.escape(post.originally)}.</p>'

    tag_spans = ""
    if post.tags:
        joined = " &middot; ".join(html.escape(t) for t in post.tags)
        tag_spans = f'<span class="meta-sep">/</span><span class="tag-label">{joined}</span>'

    nav_slots = ""
    if prev_post or next_post:
        older_html = ""
        newer_html = ""
        if prev_post:
            older_html = (
                f'<div class="post-nav-slot prev">'
                f'<span class="post-nav-label">&larr; Older</span>'
                f'<a href="../{prev_post.slug}/">{html.escape(prev_post.title)}</a>'
                f"</div>"
            )
        else:
            older_html = '<div class="post-nav-slot prev"></div>'
        if next_post:
            newer_html = (
                f'<div class="post-nav-slot next">'
                f'<span class="post-nav-label">Newer &rarr;</span>'
                f'<a href="../{next_post.slug}/">{html.escape(next_post.title)}</a>'
                f"</div>"
            )
        else:
            newer_html = '<div class="post-nav-slot next"></div>'
        nav_slots = f'\n  <nav class="post-nav" aria-label="Adjacent essays">\n    {older_html}\n    {newer_html}\n  </nav>'

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(post.title)} — {SITE_TITLE}</title>
<meta name="description" content="{html.escape(post.summary, quote=True)}">
<meta name="author" content="{SITE_AUTHOR}">
<meta property="og:title" content="{html.escape(post.title, quote=True)}">
<meta property="og:description" content="{html.escape(post.summary, quote=True)}">
<meta property="og:type" content="article">
<link rel="icon" href="{FAVICON_HREF}">
<link rel="alternate" type="application/rss+xml" title="{SITE_TITLE} — Writing" href="../feed.xml">
{READING_THEME_BOOT}
<link rel="stylesheet" href="../../assets/css/editorial.css">{katex_block}
</head>
<body>
{corner_controls_html("../../#arts")}

<main class="page">
  {nav_html("../..", active="writing")}

  <a class="back-link" href="../">&larr; All writing</a>

  <article>
    <header class="article-head">
      <div class="post-meta">
        <time datetime="{post.date.isoformat()}">{format_date_long(post.date)}</time>
        <span class="meta-sep">&middot;</span>
        <span>{post.read_minutes} min read</span>
        {tag_spans}
      </div>
      <h1>{html.escape(post.title)}</h1>
      {subtitle_html}
      {origin_html}
    </header>

    <div class="prose">
{post.body_html}
    </div>
  </article>{nav_slots}

  <footer class="site-foot">
    <span>{SITE_AUTHOR}</span>
    <span><a href="../">All writing</a> &middot; <a href="../feed.xml">RSS</a></span>
  </footer>
</main>
{READING_THEME_SCRIPT}
</body>
</html>
"""


def render_rss_feed(posts: List[Post]) -> str:
    now = email.utils.format_datetime(dt.datetime.now(dt.timezone.utc))
    items: List[str] = []
    for p in posts:
        if p.draft:
            continue
        url = f"{SITE_URL}/writing/{p.slug}/"
        desc = html.escape(p.summary or p.title)
        items.append(
            f"""\
    <item>
      <title>{html.escape(p.title)}</title>
      <link>{url}</link>
      <guid isPermaLink="true">{url}</guid>
      <pubDate>{format_rfc2822(p.date)}</pubDate>
      <description>{desc}</description>
    </item>"""
        )

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">
  <channel>
    <title>{SITE_TITLE} — Writing</title>
    <link>{SITE_URL}/writing/</link>
    <atom:link href="{SITE_URL}/writing/feed.xml" rel="self" type="application/rss+xml"/>
    <description>{html.escape(WRITING_INTRO)}</description>
    <language>en-us</language>
    <lastBuildDate>{now}</lastBuildDate>
{chr(10).join(items)}
  </channel>
</rss>
"""


def build(root: Path, include_drafts: bool = False) -> List[Post]:
    posts_dir = root / "posts"
    out_dir = root / "writing"
    out_dir.mkdir(parents=True, exist_ok=True)

    posts = load_posts(posts_dir, include_drafts=include_drafts)
    active_slugs = {p.slug for p in posts}

    # Remove stale generated slug directories inside writing/
    for child in out_dir.iterdir():
        if child.is_dir() and child.name not in active_slugs:
            shutil.rmtree(child)

    # Write archive index
    (out_dir / "index.html").write_text(render_archive_page(posts), encoding="utf-8")

    # Write individual post pages (posts sorted newest-first: index+1 is older, index-1 is newer)
    for idx, post in enumerate(posts):
        older = posts[idx + 1] if idx + 1 < len(posts) else None
        newer = posts[idx - 1] if idx - 1 >= 0 else None
        post_dir = out_dir / post.slug
        post_dir.mkdir(parents=True, exist_ok=True)
        (post_dir / "index.html").write_text(
            render_post_page(post, prev_post=older, next_post=newer),
            encoding="utf-8",
        )

    # Write RSS feed
    (out_dir / "feed.xml").write_text(render_rss_feed(posts), encoding="utf-8")
    return posts


def serve(root: Path, port: int) -> None:
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", port), handler) as httpd:
        print(f"Serving {root} at http://127.0.0.1:{port}/  (Ctrl+C to stop)")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nStopped.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build static blog for maxdgu.github.io")
    parser.add_argument("--include-drafts", action="store_true", help="Include draft: true posts")
    parser.add_argument("--serve", action="store_true", help="Start a local HTTP preview server after building")
    parser.add_argument("--port", type=int, default=8000, help="Port for --serve (default: 8000)")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent
    posts = build(root, include_drafts=args.include_drafts)
    print(f"Built {len(posts)} post(s) into {root / 'writing'}:")
    for p in posts:
        math_tag = " [math]" if p.math else ""
        draft_tag = " [draft]" if p.draft else ""
        print(f"  - {p.date.isoformat()}  /writing/{p.slug}/  ({p.word_count} words){math_tag}{draft_tag}")

    if args.serve:
        serve(root, args.port)


if __name__ == "__main__":
    main()
