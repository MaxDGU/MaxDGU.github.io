---
title: "Title of your post"
subtitle: "Optional one-line italic deck under the title."
date: 2026-12-11
slug: my-post-slug
tags: [Research]
draft: true
---

Copy this file to `posts/YYYY-MM-DD-your-slug.md`, remove `draft: true`, and run:

```bash
python3 build_blog.py
```

Inline math like $p(x \mid \mathcal{T})$ and display equations work automatically (KaTeX loads only on pages containing math):

$$
\mathcal{L}(\theta) = \mathbb{E}_{\mathcal{T} \sim p(\mathcal{T})} \left[ \mathcal{L}_{\mathcal{T}}\!\left(U_{\mathcal{T}}(\theta)\right) \right]
$$

Footnotes are supported too[^1].

[^1]: Footnotes render in an archival Notes section at the end of the post.
