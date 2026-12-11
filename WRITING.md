# Authoring Notes (`maxdgu.github.io`)

## Adding a new post

1. Copy `posts/_template.md` to `posts/YYYY-MM-DD-your-slug.md`.
2. Fill in the frontmatter (`title`, `subtitle`, `date`, `slug`, `tags`, optional `draft: true` while drafting).
3. Put any local figures in `assets/blog/<your-slug>/` and reference them as:
   ```markdown
   ![Caption text](/assets/blog/<your-slug>/figure.png)
   ```
4. Build static HTML + RSS feed (uses Python 3 standard library only — no packages required):
   ```bash
   python3 build_blog.py
   ```
5. Preview locally (include `--include-drafts` if previewing a draft):
   ```bash
   python3 build_blog.py --serve --port 8000
   ```
6. Commit and push to `master` to deploy via GitHub Pages.

## Supported Markdown features

- Standard headings (`##`, `###`, `####`), lists, blockquotes, links, inline/fenced code, horizontal rules (`---` renders as a brass diamond).
- **LaTeX math**: `$...$` inline and `$$...$$` display blocks (KaTeX loads automatically only on pages that use math).
- **Figures**: standalone `![Caption](/assets/blog/...)` renders as `<figure>` + `<figcaption>`.
- **Footnotes**: inline `[^1]` with `[^1]: Note text` at the bottom.

## Updating News or Publications

Edit the `#news` and `#publications` sections directly in `index.html`.
