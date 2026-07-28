from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

import markdown
from jinja2 import Environment, FileSystemLoader, select_autoescape

from common import (
    PUBLIC_DIR, SITE_DIR, OUTPUT_DIR, absolute_url, ensure_clean_dir,
    find_card_image, format_date, load_episodes, load_site, slugify_simple,
    usable_thumbnail_url
)

# Shown when an episode has no card image of its own -- the original
# behaviour, now a last resort rather than the only option.
DEFAULT_CARD_IMAGE = "/static/img/card-stickman.svg"


def copy_static() -> None:
    shutil.copytree(SITE_DIR / "static", PUBLIC_DIR / "static", dirs_exist_ok=True)
    social_dir = OUTPUT_DIR / "social"
    if social_dir.exists():
        shutil.copytree(social_dir, PUBLIC_DIR / "social", dirs_exist_ok=True)


def resolve_card_image(episode: dict) -> None:
    """Set episode['card_image'] and episode['card_image_is_photo'], copying a
    local card image into public/static/episodes/ when one exists.

    Fallback chain, best first:
      1. content/episode_images/<slug>.<ext> -- a real file, synced from the
         production episode's web/ folder by sync_web_images.py. Preferred:
         served from our own domain, so it can't break when something changes
         upstream, and it's the only option that works for an episode with no
         video live yet.
      2. episode['thumbnail_url'] -- the YouTube CDN thumbnail, which
         import_episode.py already records for every published episode. Zero
         work, but it hotlinks a third-party host: it makes every visitor's
         browser hit img.youtube.com, and maxresdefault 404s for videos where
         YouTube never generated that size. Fine as a stopgap, not as the
         permanent answer for an episode that matters.
      3. The stock SVG -- what every card used before this existed.

    card_image_is_photo distinguishes 1 and 2 (real 16:9 artwork that should
    fill the card) from 3 (a centred line-art glyph); the template turns that
    into a CSS class, since the two need different object-fit treatment.
    """
    local = find_card_image(episode["slug"])
    if local is not None:
        destination = PUBLIC_DIR / "static" / "episodes" / local.name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(local, destination)
        episode["card_image"] = f"/static/episodes/{local.name}"
        episode["card_image_is_photo"] = True
        return

    remote = usable_thumbnail_url(episode)
    if remote:
        episode["card_image"] = remote
        episode["card_image_is_photo"] = True
        # maxresdefault.jpg IS NOT ALWAYS GENERATED (verified 28 Jul 2026, not
        # theoretical: 3 of the 7 published episodes -- attachment-to-objects,
        # crows-grudges, why-we-trust-faces -- return a hard 404 for it right
        # now, because YouTube only produces that size when the source upload
        # was high-resolution enough). Without a fallback those cards render as
        # a broken image icon. mqdefault.jpg (320x180) is generated for every
        # video without exception and is true 16:9, unlike hqdefault/sddefault
        # which are 4:3 and would letterbox inside the card. Handled client-
        # side via onerror rather than by probing at build time, so builds stay
        # offline-capable and fast.
        episode["card_image_fallback"] = _mq_variant(remote)
        return
    # (Chain continues client-side in main.js: if the mqdefault entry above
    # also fails -- which happens when the VIDEO isn't public, not just when a
    # thumbnail size is missing -- the card lands on the stock SVG rather than
    # a broken-image icon. Verified 28 Jul 2026 against three published
    # episodes whose video IDs return 403 from YouTube's oEmbed endpoint and
    # 404 for every thumbnail size.)

    episode["card_image"] = DEFAULT_CARD_IMAGE
    episode["card_image_is_photo"] = False


def notice_name(site: dict) -> str:
    """The name shown in the SHORT copyright notice (footer, meta, per-episode).

    "Hardwired Stickman" is a pseudonym: a real, normal and fully protected way
    to publish, but the term of protection differs depending on whether the
    author behind it is publicly identified.

    Under Berne Art. 7(3), a pseudonymous work gets 50 years from publication
    rather than life + 50 -- EXCEPT where "the pseudonym adopted by the author
    leaves no doubt as to his identity", or where the author discloses his
    identity within that period, in which case the ordinary term applies. The
    national implementations follow the same shape: Australia's Copyright Act
    1968 s.34 gives 70 years from first publication for a pseudonymous work
    unless the author's identity is disclosed or generally known, and
    17 U.S.C. s.302(c) gives 95/120 years unless the author is identified in
    Copyright Office records, whereupon it becomes life + 70.

    So keeping the brand AND naming the person behind it is not a compromise
    between the two -- it is strictly the stronger position: the pseudonym
    stays the public identity, while the disclosure secures the longer term
    and gives the moral-rights assertion a natural person to attach to.

    notice_style: "both" (default) | "person" | "brand".
    """
    cfg = site.get("copyright") or {}
    holder = cfg.get("holder") or site.get("author_name") or site.get("site_name")
    brand = cfg.get("holder_publishing_as")
    style = (cfg.get("notice_style") or "both").strip().lower()
    if not brand or style == "person":
        return holder
    if style == "brand":
        return brand
    return f"{holder}, writing as {brand}"


def copyright_years(site: dict, episodes: list[dict]) -> str:
    """"2026" or "2026-2027" -- first year of publication to the current year.

    A copyright notice states the year of FIRST publication (Universal
    Copyright Convention Art. III); a range is the conventional way to cover a
    body of work published across several years. Computed rather than
    hard-coded so the notice can't silently go stale in January.
    """
    first = int((site.get("copyright") or {}).get("first_year") or 0)
    years = [int(e["published_at"][:4]) for e in episodes if e.get("published_at")]
    if years:
        first = min([first] + years) if first else min(years)
    current = datetime.now(timezone.utc).year
    if not first:
        first = current
    latest = max(current, *years) if years else current
    return str(first) if first == latest else f"{first}–{latest}"


_NUMBER_WORDS = {
    1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six",
    7: "seven", 8: "eight", 9: "nine", 10: "ten", 11: "eleven", 12: "twelve",
}


def spell_number(value: int) -> str:
    """Small cardinals as words, anything larger as digits.

    Added 28 Jul 2026: episode.html hard-coded the heading "Three key
    findings" for every episode, but the real counts run 3-5 (and a future
    episode could carry any number) -- so the heading was factually wrong on
    9 of the 10 episodes on file, directly contradicting a numbered list
    running 01..05 immediately below it.
    """
    return _NUMBER_WORDS.get(value, str(value))


def _mq_variant(url: str) -> str:
    """The always-present mqdefault sibling of a YouTube thumbnail URL."""
    for size in ("maxresdefault", "sddefault", "hqdefault", "hq720"):
        if size in url:
            return url.replace(size, "mqdefault")
    return url


def render_to(env: Environment, template: str, destination: Path, **context) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(env.get_template(template).render(**context), encoding="utf-8")


def build_sitemap(site: dict, episodes: list[dict]) -> None:
    paths = [
        ("", None),
        ("episodes/", None),
        ("human-behaviour/", None),
        ("animal-behaviour/", None),
        ("about/", None),
        ("privacy/", None),
        ("copyright/", None),
    ]
    for episode in episodes:
        paths.append((f"episodes/{episode['slug']}/", episode.get("updated_at") or episode["published_at"]))

    entries = []
    for path, lastmod in paths:
        loc = absolute_url(site["site_url"], path)
        lastmod_xml = f"<lastmod>{lastmod[:10]}</lastmod>" if lastmod else ""
        entries.append(f"<url><loc>{xml_escape(loc)}</loc>{lastmod_xml}</url>")

    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(entries)
        + "\n</urlset>\n"
    )
    (PUBLIC_DIR / "sitemap.xml").write_text(xml, encoding="utf-8")


def build_rss(site: dict, episodes: list[dict]) -> None:
    items = []
    for episode in episodes[:30]:
        link = absolute_url(site["site_url"], f"episodes/{episode['slug']}/")
        published = datetime.fromisoformat(episode["published_at"]).strftime("%a, %d %b %Y %H:%M:%S %z")
        items.append(f"""
        <item>
          <title>{xml_escape(episode['title'])}</title>
          <link>{xml_escape(link)}</link>
          <guid>{xml_escape(link)}</guid>
          <pubDate>{published}</pubDate>
          <description>{xml_escape(episode['summary'])}</description>
        </item>""")

    # xml-stylesheet: browsers show a raw document tree for an unstyled feed
    # ("This XML file does not appear to have any style information"), which
    # reads as broken to anyone who clicks the RSS link to look rather than to
    # subscribe. Feed readers ignore this line entirely, so it can't affect
    # subscribers. The declaration and the PI must both sit flush at the start
    # of the file -- leading whitespace before <?xml makes the document
    # malformed -- hence the dedented literal below.
    #
    # Also adds atom:link rel="self" (required for a clean RSS validation) and
    # a <copyright> element, so the feed carries the same notice as the pages.
    feed_url = absolute_url(site["site_url"], "rss.xml")
    notice = f"© {copyright_years(site, episodes)} {notice_name(site)}. All rights reserved."
    rss = f"""<?xml version="1.0" encoding="UTF-8"?>
<?xml-stylesheet type="text/xsl" href="/static/rss.xsl"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">
  <channel>
    <title>{xml_escape(site['site_name'])}</title>
    <link>{xml_escape(site['site_url'])}</link>
    <atom:link href="{xml_escape(feed_url)}" rel="self" type="application/rss+xml"/>
    <description>{xml_escape(site['description'])}</description>
    <language>{xml_escape(site['language'])}</language>
    <copyright>{xml_escape(notice)}</copyright>
    {''.join(items)}
  </channel>
</rss>
"""
    (PUBLIC_DIR / "rss.xml").write_text(rss, encoding="utf-8")


def main() -> None:
    site = load_site()
    episodes = load_episodes()
    ensure_clean_dir(PUBLIC_DIR)
    copy_static()

    env = Environment(
        loader=FileSystemLoader(SITE_DIR / "templates"),
        autoescape=select_autoescape(["html", "xml"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["date"] = format_date
    env.filters["slug"] = slugify_simple
    env.filters["spell"] = spell_number
    env.globals["absolute_url"] = absolute_url
    # Global so base.html's footer + rights metadata get it on EVERY page
    # without each render_to() call having to remember to pass it.
    env.globals["copyright_years"] = copyright_years(site, episodes)
    env.globals["notice_name"] = notice_name(site)

    categories: dict[str, list[dict]] = {}
    for episode in episodes:
        episode["article_html"] = markdown.markdown(
            episode["article_markdown"],
            extensions=["extra", "sane_lists"]
        )
        episode["page_url"] = absolute_url(site["site_url"], f"episodes/{episode['slug']}/")
        episode["social_card_url"] = absolute_url(
            site["site_url"], f"social/{episode['slug']}/pinterest/pin-01.jpg"
        )
        resolve_card_image(episode)
        categories.setdefault(episode["category"], []).append(episode)

    render_to(env, "index.html", PUBLIC_DIR / "index.html",
              site=site, episodes=episodes[:6], all_episodes=episodes)
    render_to(env, "list.html", PUBLIC_DIR / "episodes" / "index.html",
              site=site, title="All Episodes", intro="Every Hardwired Stickman explainer.", episodes=episodes)

    for category, category_episodes in categories.items():
        slug = slugify_simple(category)
        render_to(env, "list.html", PUBLIC_DIR / slug / "index.html",
                  site=site, title=category, intro=f"Research-backed explainers about {category.lower()}.",
                  episodes=category_episodes)

    # Ensure category landing pages exist even before content is added.
    for category in ["Human Behaviour", "Animal Behaviour"]:
        slug = slugify_simple(category)
        destination = PUBLIC_DIR / slug / "index.html"
        if not destination.exists():
            render_to(env, "list.html", destination,
                      site=site, title=category,
                      intro=f"Research-backed explainers about {category.lower()}.",
                      episodes=[])

    by_slug = {episode["slug"]: episode for episode in episodes}
    for episode in episodes:
        related = [by_slug[s] for s in episode.get("related_slugs", []) if s in by_slug]
        render_to(
            env, "episode.html",
            PUBLIC_DIR / "episodes" / episode["slug"] / "index.html",
            site=site, episode=episode, related=related
        )

    render_to(env, "about.html", PUBLIC_DIR / "about" / "index.html", site=site)
    render_to(env, "privacy.html", PUBLIC_DIR / "privacy" / "index.html", site=site)
    render_to(env, "copyright.html", PUBLIC_DIR / "copyright" / "index.html",
              site=site,
              copyright_updated=datetime.now(timezone.utc).strftime("%d %B %Y").lstrip("0"))
    render_to(env, "404.html", PUBLIC_DIR / "404.html", site=site)

    search_index = [
        {
            "title": e["title"],
            "summary": e["summary"],
            "category": e["category"],
            "url": f"/episodes/{e['slug']}/"
        }
        for e in episodes
    ]
    (PUBLIC_DIR / "search-index.json").write_text(json.dumps(search_index, indent=2), encoding="utf-8")
    # robots.txt is where the /copyright/ page's text-and-data-mining
    # reservation gets actual teeth. Stating the reservation only in prose
    # would leave it unreadable to the crawlers it's aimed at; these
    # directives are the machine-readable half of the same reservation, and
    # the ones that are honoured are honoured at the crawl stage rather than
    # after the fact. Ordinary search crawlers are unaffected -- discovery
    # still matters, so User-agent: * keeps Allow: /.
    # TRAINING crawlers: exist to build training corpora. Blocking these costs
    # nothing in discoverability -- Google-Extended and Applebot-Extended in
    # particular are training-only opt-outs that have no effect on Search.
    training_crawlers = [
        "GPTBot",                                    # OpenAI, training
        "ClaudeBot", "Claude-Web", "anthropic-ai",   # Anthropic
        "Google-Extended",                           # Google, Gemini training only
        "Applebot-Extended",                         # Apple, training only
        "meta-externalagent", "FacebookBot",         # Meta (NOT facebookexternalhit,
                                                     #  which serves link previews)
        "CCBot",                                     # Common Crawl
        "Bytespider",                                # ByteDance
        "Amazonbot", "cohere-ai", "Diffbot", "omgili",
    ]
    # AI SEARCH / user-initiated fetchers: these are how an assistant cites a
    # page when someone asks about it, or fetches a link a user pasted. Blocking
    # them is a real reservation of rights but it has a genuine cost -- the site
    # stops appearing in AI search citations, and a reader who asks an assistant
    # about an episode gets nothing back. Kept configurable rather than decided
    # silently: set "block_ai_search": false in site.json's copyright block to
    # allow them while still refusing every training crawler above.
    ai_search_crawlers = [
        "OAI-SearchBot", "ChatGPT-User",             # OpenAI search / user fetch
        "PerplexityBot", "Perplexity-User",          # Perplexity search / user fetch
    ]
    cfg = site.get("copyright") or {}
    ai_crawlers = list(training_crawlers)
    if cfg.get("block_ai_search", True):
        ai_crawlers += ai_search_crawlers

    blocks = ["User-agent: *\nAllow: /\n"]
    blocks.append(
        "# Text and data mining, AI training and corpus construction are\n"
        "# expressly reserved by the rights holder. See "
        f"{absolute_url(site['site_url'], 'copyright/')}\n"
    )
    for agent in ai_crawlers:
        blocks.append(f"User-agent: {agent}\nDisallow: /\n")
    blocks.append(f"Sitemap: {absolute_url(site['site_url'], 'sitemap.xml')}\n")
    (PUBLIC_DIR / "robots.txt").write_text("\n".join(blocks), encoding="utf-8")

    build_sitemap(site, episodes)
    build_rss(site, episodes)

    print(f"Built {len(episodes)} episode(s) into {PUBLIC_DIR}")


if __name__ == "__main__":
    main()
