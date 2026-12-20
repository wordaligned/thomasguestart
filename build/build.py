#!/usr/bin/env python3
"""Build thomasguest.art static site from posts and images."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from typing import Iterable
from urllib.parse import parse_qs, quote, urlparse
from xml.sax.saxutils import escape as xml_escape

import markdown
from PIL import Image, ImageDraw, ImageFont

from spellchecker import SpellChecker

BUILD_DIR = Path(__file__).resolve().parent
ROOT = BUILD_DIR.parent
POSTS_DIR = BUILD_DIR / "posts"
CAROUSEL_DIR = POSTS_DIR / "carousel"
IMAGES_DIR = ROOT / "images"
PAGES_DIR = BUILD_DIR / "pages"
STATIC_DIR = ROOT / "static"
STATE_FILE = ROOT / ".build-state.json"
PRODUCTS_FILE = BUILD_DIR / "products.json"

SITE_NAME = "thomasguest.art"
SITE_HEADER_NAME = "Thomas Guest Art"
SITE_HEADER_TAGLINE = "Original art, hand made in Swansea, for sale"
FOOTER_NAME = "Thomas Guest | Artist and printmaker"
SITE_URL = "https://thomasguest.art"
AUTHOR_NAME = "Thomas Guest"
AUTHOR_EMAIL = "thomas.guest@gmail.com"
INSTAGRAM_URL = "https://www.instagram.com/thosguest"
ETSY_URL = "https://thomasguestart.etsy.com"

HEADER_IMAGE_SOURCE = BUILD_DIR / "images" / "me.jpg"
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SEPARATOR_RE = re.compile(r"^-{5,}\s*$")
EM_DASH_RE = re.compile(r"(?<![-])--(?![-])")
WORD_RE = re.compile(r"[A-Za-z']+")
INLINE_IMAGE_RE = re.compile(r"!\[[^\]]*\]\(/images/([^)]+)\)")
PROSE_IMG_RE = re.compile(r'<img([^>]*?\s)src="/images/([^"]+)"([^>]*)>', re.IGNORECASE)
VIDEO_MACRO_RE = re.compile(r"\[\[VIDEO\]\]")
CAROUSEL_MACRO_RE = re.compile(r"(?:<p>\s*)?\[\[CAROUSEL\]\](?:\s*</p>)?", re.IGNORECASE)
YOUTUBE_MACRO_RE = re.compile(r"\[\[YOUTUBE\s+(https?://[^\s\]]+)\]\]")
STRIPE_HEADER_RE = re.compile(r'^([^\s]+)(?:\s+"([^"]*)")?$')
HOME_IMAGE_PARAGRAPH_RE = re.compile(r"<p>(<img\b[^>]*>)</p>", re.IGNORECASE)
HOME_IMAGE_SOURCE_RE = re.compile(
    r"(?m)^\s*(?:\[\[FIGURE\s+([^\]\s]+)\s*\]\]|!\[([^\]]*)\]\((?:/)?images/thumbnails/([^)]+)\))\s*$",
    re.IGNORECASE,
)

THUMB_MAX = 420
DETAIL_MAX = 1400
DETAIL_MOBILE_MAX = 900
AVATAR_SIZE = 128
AVATAR_RETINA = 256

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
log = logging.getLogger("build")


@dataclass
class Post:
    slug: str
    title: str
    post_type: str
    media: list[str]
    size: str
    date: str
    tags: list[str]
    pinned: int | None
    body_md: str
    body_html: str
    source_path: Path
    content_hash: str
    etsy_listing_id: str | None = None
    stripe_payment_url: str | None = None
    stripe_button_label: str | None = None
    products: list[dict] | None = None
    sold_out: bool = False

    @property
    def etsy_url(self) -> str | None:
        if not self.etsy_listing_id:
            return None
        return f"https://www.etsy.com/listing/{self.etsy_listing_id.strip()}"
    
    @property
    def purchase_url(self) -> str | None:
        return self.stripe_payment_url or self.etsy_url

    @property
    def purchase_label(self) -> str:
        if self.stripe_button_label:
            return self.stripe_button_label
        if self.stripe_payment_url:
            return "Buy"
        return "Buy on Etsy"


@dataclass
class Page:
    slug: str
    title: str
    menu_title: str | None
    description: str | None
    body_md: str
    body_html: str
    source_path: Path
    content_hash: str


def read_text(path: Path) -> str:
    data = path.read_bytes()
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("windows-1252")


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")


def read_json(path: Path) -> dict:
    if path.exists():
        return json.loads(read_text(path))
    return {}


def write_json(path: Path, data: dict) -> None:
    write_text(path, json.dumps(data, indent=2, sort_keys=True) + "\n")


def products_for_slug(slug: str) -> list[dict]:
    catalog = read_json(PRODUCTS_FILE)
    return [
        product
        for product in catalog.get("products", [])
        if product.get("slug") == slug
    ]


def product_image_filename(image: str | None, fallback_slug: str) -> str:
    image_name = (image or fallback_slug).strip()
    image_path = Path(image_name)
    if not image_path.suffix:
        image_name = f"{image_name}.jpg"
    return Path(image_name).name


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def ensure_image_source(filename: str) -> Path:
    """Return source image path, bootstrapping from build staging if needed."""
    target = IMAGES_DIR / filename
    if target.exists():
        return target

    staged = BUILD_DIR / "images" / filename
    if staged.exists():
        IMAGES_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(staged, target)
        log.info("Copied staged image %s -> %s", staged, target)
        return target

    raise FileNotFoundError(
        f"Missing image '{filename}': expected {target} (or staged copy at {staged})"
    )


def ensure_source_image(slug: str) -> Path:
    return ensure_image_source(f"{slug}.jpg")


def extract_markdown_images(body_md: str) -> list[str]:
    seen: set[str] = set()
    names: list[str] = []
    for filename in INLINE_IMAGE_RE.findall(body_md):
        if filename not in seen:
            seen.add(filename)
            names.append(filename)
    return names


def enhance_prose_images(body_html: str) -> str:
    def replace(match: re.Match[str]) -> str:
        before, filename, after = match.groups()
        stem = Path(filename).stem
        suffix = Path(filename).suffix
        if stem.endswith("-mobile"):
            return match.group(0)
        mobile = f"{stem}-mobile{suffix}"
        return (
            f'<picture>'
            f'<source media="(max-width: 768px)" srcset="/images/{mobile}">'
            f'<img{before}src="/images/{filename}"{after}>'
            f"</picture>"
        )

    return PROSE_IMG_RE.sub(replace, body_html)


def carousel_image_files(slug: str) -> list[Path]:
    source_dir = CAROUSEL_DIR / slug
    if not source_dir.is_dir():
        return []
    numbered_images = [
        path for path in source_dir.iterdir()
        if path.is_file() and re.fullmatch(r"\d+\.jpe?g", path.name, re.IGNORECASE)
    ]
    return sorted(numbered_images, key=lambda path: int(path.stem))


def embed_carousel_macros(body_html: str, slug: str, title: str) -> str:
    if not CAROUSEL_MACRO_RE.search(body_html):
        return body_html

    images = carousel_image_files(slug)
    if not images:
        raise FileNotFoundError(
            f"Post '{slug}' uses [[CAROUSEL]] but has no numbered images in "
            f"{CAROUSEL_DIR.name}/{slug}"
        )

    slides: list[str] = []
    indicators: list[str] = []
    total = len(images)
    for index, source in enumerate(images):
        number = index + 1
        filename = f"{number}.jpg"
        image_url = site_href(f"/images/carousel/{slug}/{filename}")
        mobile_url = site_href(f"/images/carousel/{slug}/{number}-mobile.jpg")
        slides.append(
            f'<figure class="post-carousel__slide" role="group" '
            f'aria-roledescription="slide" aria-label="{number} of {total}">'
            f'<picture><source media="(max-width: 768px)" srcset="{mobile_url}">'
            f'<img src="{image_url}" alt="{escape(title)} — slide {number} of {total}" '
            f'loading="lazy"></picture></figure>'
        )
        current = ' aria-current="true"' if index == 0 else ""
        indicators.append(
            f'<button type="button" class="post-carousel__dot" data-carousel-dot="{index}" '
            f'aria-label="Go to slide {number}"{current}></button>'
        )

    carousel = (
        f'<section class="post-carousel" data-carousel aria-label="Images of {escape(title)}" '
        f'aria-roledescription="carousel">'
        f'<div class="post-carousel__viewport" data-carousel-viewport tabindex="0">'
        f'{"".join(slides)}</div>'
        f'<div class="post-carousel__controls">'
        f'<button type="button" class="post-carousel__arrow" data-carousel-prev aria-label="Previous slide" disabled>‹</button>'
        f'<span class="post-carousel__status" data-carousel-status aria-live="polite">Slide 1 of {total}</span>'
        f'<button type="button" class="post-carousel__arrow" data-carousel-next aria-label="Next slide">›</button>'
        f'</div><div class="post-carousel__dots" aria-label="Choose a slide">{"".join(indicators)}</div>'
        f'</section>'
    )
    return CAROUSEL_MACRO_RE.sub(lambda _: carousel, body_html)


def embed_video_macros(body_html: str, slug: str) -> str:
    if not VIDEO_MACRO_RE.search(body_html):
        return body_html

    video_path = ROOT / "videos" / f"{slug}.mp4"
    if not video_path.exists():
        log.warning(
            "Post '%s' uses [[VIDEO]] but missing %s",
            slug,
            video_path.relative_to(ROOT),
        )

    video_player = (
        f'<video controls preload="metadata" class="post-video">'
        f'<source src="/videos/{slug}.mp4" type="video/mp4">'
        f'Your browser does not support HTML5 video.'
        f'</video>'
    )
    return VIDEO_MACRO_RE.sub(video_player, body_html)


def youtube_embed_url(url: str) -> str | None:
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower().replace("www.", "")
    path = parsed.path or ""
    query = parsed.query

    if host == "youtu.be":
        video_id = path.strip("/")
    elif host.endswith("youtube.com"):
        if path.startswith("/shorts/"):
            video_id = path.split("/", 2)[-1]
        elif path.startswith("/embed/"):
            video_id = path.split("/", 2)[-1]
        elif path.startswith("/watch"):
            video_id = parse_qs(query).get("v", [""])[0]
        else:
            return None
    else:
        return None

    if not video_id:
        return None
    video_id = video_id.split("?")[0].split("&")[0]
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        return None
    return f"https://www.youtube.com/embed/{video_id}?playsinline=1&rel=0"


def embed_youtube_macros(body_html: str) -> str:
    if not YOUTUBE_MACRO_RE.search(body_html):
        return body_html

    def replace(match: re.Match[str]) -> str:
        url = match.group(1)
        embed_url = youtube_embed_url(url)
        if not embed_url:
            log.warning("Unsupported YouTube URL: %s", url)
            return match.group(0)

        parsed = urlparse(url.strip())
        short_url = parsed.netloc.lower().replace("www.", "") == "youtu.be" or (
            parsed.netloc.lower().replace("www.", "").endswith("youtube.com")
            and parsed.path.startswith("/shorts/")
        )
        class_name = "youtube-embed youtube-embed--short" if short_url else "youtube-embed"
        return (
            f'<div class="{class_name}">'
            f'<iframe src="{embed_url}" title="YouTube video player" '
            'loading="lazy" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" '
            'allowfullscreen referrerpolicy="strict-origin-when-cross-origin"></iframe>'
            '</div>'
        )

    return YOUTUBE_MACRO_RE.sub(replace, body_html)


def transform_text(text: str, context: str) -> str:
    updated = text
    if "'" in updated:
        count = updated.count("'")
        updated = updated.replace("'", "\u2019")
        log.info("%s: converted %d straight apostrophe(s) to typographic quotes", context, count)

    def replace_em_dash(match: re.Match[str]) -> str:
        return "\u2014"

    new_text, replacements = EM_DASH_RE.subn(replace_em_dash, updated)
    if replacements:
        log.info("%s: converted %d double hyphen(s) to em dashes", context, replacements)
        updated = new_text

    return updated


def parse_page(path: Path) -> Page:
    slug = path.name
    if not SLUG_RE.fullmatch(slug):
        raise ValueError(f"Invalid page slug '{slug}' (use lowercase letters, digits, hyphens)")

    raw = read_text(path)
    lines = raw.splitlines()
    header: dict[str, str] = {}
    separator_index = None

    for index, line in enumerate(lines):
        if SEPARATOR_RE.match(line):
            separator_index = index
            break
        if ":" in line:
            key, value = line.split(":", 1)
            header[re.sub(r"\s+", "_", key.strip().lower())] = value.strip()

    if separator_index is None:
        raise ValueError(f"Page '{slug}' is missing a header separator (five or more hyphens)")

    title = header.get("title")
    if not title:
        raise ValueError(f"Page '{slug}' is missing a title")

    body_md = "\n".join(lines[separator_index + 1 :]).strip("\n")
    body_md = transform_text(body_md, f"page '{slug}' body")

    body_html = markdown.markdown(
        body_md,
        extensions=["extra", "smarty"],
        output_format="html5",
    )
    body_html = enhance_prose_images(body_html)
    body_html = embed_youtube_macros(body_html)

    for image_name in extract_markdown_images(body_md):
        ensure_image_source(image_name)

    return Page(
        slug=slug,
        title=title,
        menu_title=header.get("menu_title") or header.get("menu-title"),
        description=header.get("description"),
        body_md=body_md,
        body_html=body_html,
        source_path=path,
        content_hash=content_hash(raw),
    )


def load_pages() -> list[Page]:
    pages: list[Page] = []
    if not PAGES_DIR.exists():
        return pages

    for path in sorted(PAGES_DIR.iterdir()):
        if not path.is_file() or path.name.startswith("."):
            continue
        if path.name.endswith("~"):
            log.debug("Skipping backup page file %s", path.name)
            continue
        if not SLUG_RE.fullmatch(path.name):
            log.debug("Skipping non-page file %s", path.name)
            continue
        if path.name == "index":
            continue
        pages.append(parse_page(path))
    return pages


def parse_post(path: Path) -> Post:
    slug = path.name
    if not SLUG_RE.fullmatch(slug):
        raise ValueError(f"Invalid post slug '{slug}' (use lowercase letters, digits, hyphens)")

    raw = read_text(path)
    lines = raw.splitlines()
    header: dict[str, str] = {}
    separator_index = None

    for index, line in enumerate(lines):
        if SEPARATOR_RE.match(line):
            separator_index = index
            break
        if ":" in line:
            key, value = line.split(":", 1)
            header[key.strip().lower()] = value.strip()

    if separator_index is None:
        raise ValueError(f"Post '{slug}' is missing a header separator (five or more hyphens)")

    required = ("title", "size", "date", "tags")
    missing = [key for key in required if key not in header]
    if missing:
        raise ValueError(f"Post '{slug}' is missing header field(s): {', '.join(missing)}")

    post_type = header.get("type")
    if not post_type:
        raise ValueError(f"Post '{slug}' is missing a type header")

    media_value = header.get("media")
    if not media_value:
        raise ValueError(f"Post '{slug}' is missing a media header")
    media = [item.strip() for item in media_value.split(",") if item.strip()]
    if not media:
        raise ValueError(f"Post '{slug}' must include at least one media item")

    body_md = "\n".join(lines[separator_index + 1 :]).strip("\n")
    body_md = transform_text(body_md, f"post '{slug}' body")

    pinned = None
    if "pinned" in header:
        pinned = int(header["pinned"])

    tags = [tag.strip() for tag in header["tags"].split(",") if tag.strip()]
    if not tags:
        raise ValueError(f"Post '{slug}' must include at least one tag")

    sold_out = bool(header.get("sold", "").strip())

    etsy_listing_id = None
    if "etsy" in header:
        etsy_listing_id = header["etsy"].strip() or None

    stripe_payment_url = None
    stripe_button_label = None
    if "stripe" in header:
        stripe_value = header["stripe"].strip()
        stripe_match = STRIPE_HEADER_RE.match(stripe_value)
        if not stripe_match:
            raise ValueError(f"Post '{slug}' has an invalid Stripe header")
        stripe_payment_url = stripe_match.group(1)
        stripe_button_label = stripe_match.group(2)

    body_html = markdown.markdown(
        body_md,
        extensions=["extra", "smarty"],
        output_format="html5",
    )
    body_html = enhance_prose_images(body_html)
    body_html = embed_video_macros(body_html, slug)
    body_html = embed_carousel_macros(body_html, slug, header["title"])
    body_html = embed_youtube_macros(body_html)

    for image_name in extract_markdown_images(body_md):
        ensure_image_source(image_name)

    return Post(
        slug=slug,
        title=header["title"],
        post_type=post_type,
        media=media,
        size=header["size"],
        date=header["date"],
        tags=tags,
        pinned=pinned,
        body_md=body_md,
        body_html=body_html,
        source_path=path,
        content_hash=content_hash(raw),
        etsy_listing_id=etsy_listing_id,
        stripe_payment_url=stripe_payment_url,
        stripe_button_label=stripe_button_label,
        products=products_for_slug(slug),
        sold_out=sold_out,
    )


def load_posts() -> list[Post]:
    posts: list[Post] = []
    if not POSTS_DIR.exists():
        return posts

    for path in sorted(POSTS_DIR.iterdir()):
        if not path.is_file() or path.name.startswith("."):
            continue
        if path.name.endswith("~"):
            log.debug("Skipping backup post file %s", path.name)
            continue
        if not SLUG_RE.fullmatch(path.name):
            log.debug("Skipping non-post file %s", path.name)
            continue
        posts.append(parse_post(path))
        ensure_source_image(path.name)
    return posts


def spell_check_post(post: Post, spell: SpellChecker) -> None:
    words = WORD_RE.findall(post.body_md)
    unknown = sorted({word.lower() for word in words if word.lower() not in spell})
    if unknown:
        log.warning(
            "Spell check for new post '%s': possible misspellings: %s",
            post.slug,
            ", ".join(unknown),
        )
    else:
        log.info("Spell check for new post '%s': no issues found", post.slug)


def update_spell_check_state(posts: Iterable[Post]) -> None:
    state = read_json(STATE_FILE)
    known = state.setdefault("posts", {})
    spell = SpellChecker()

    for post in posts:
        previous = known.get(post.slug)
        if previous and previous.get("content_hash") == post.content_hash:
            continue
        spell_check_post(post, spell)
        known[post.slug] = {
            "content_hash": post.content_hash,
            "spell_checked": True,
        }

    write_json(STATE_FILE, state)


def save_jpeg(image: Image.Image, path: Path, *, quality: int = 85) -> bool:
    """Save `image` as a JPEG to `path`.

    If the destination already exists and the JPEG bytes would be identical,
    the file is not rewritten and the function returns False. Otherwise the
    file is written and the function returns True.
    """
    from io import BytesIO

    path.parent.mkdir(parents=True, exist_ok=True)
    rgb = image.convert("RGB")

    buf = BytesIO()
    rgb.save(buf, format="JPEG", quality=quality, optimize=True)
    data = buf.getvalue()

    if path.exists():
        try:
            existing = path.read_bytes()
            if existing == data:
                return False
        except Exception:
            # If we can't read existing file for any reason, fall through and overwrite
            pass

    path.write_bytes(data)
    return True



def create_watermarked_image(
    source: Path, destination: Path, *, text: str = "© thomasguest.art", target_ratio: float | None = None
) -> None:
    """Create a bottom-right watermark on a copy of `source` and write to `destination`.

    If `target_ratio` is provided the image will be padded with black bars to match that
    ratio before the watermark is applied. This padding is only applied to the watermarked
    output so the main web and mobile images remain unpadded.
    """
    destination.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as im:
        base = im.convert("RGBA")
        width, height = base.size

        draw_canvas = base

        # optionally pad to target ratio into a new canvas so original image is not modified
        if target_ratio is not None:
            try:
                current = width / height if height else 0
                if abs(current - target_ratio) > 0.001:
                    if target_ratio > current:
                        new_w = int(round(target_ratio * height))
                        new_h = height
                    else:
                        new_w = width
                        new_h = int(round(width / target_ratio))

                    canvas = Image.new("RGBA", (new_w, new_h), (0, 0, 0, 255))
                    left = (new_w - width) // 2
                    top = (new_h - height) // 2
                    canvas.paste(base, (left, top))
                    draw_canvas = canvas
            except Exception:
                log.exception("Failed to pad image %s to ratio %s", source, target_ratio)
                raise

        draw = ImageDraw.Draw(draw_canvas)

        # choose font size relative to image width
        font_size = max(12, int(draw_canvas.size[0] * 0.04))
        font = ImageFont.truetype("arial.ttf", font_size)
        _, _, text_w, text_h = draw.textbbox((0, 0), text, font=font)

        padding = int(draw_canvas.size[0] * 0.02)
        x = draw_canvas.size[0] - padding - text_w
        y = draw_canvas.size[1] - padding - text_h

        # draw text with a slight stroke for contrast
        draw.text((x, y), text, font=font, fill=(255, 255, 255, 200), stroke_width=2, stroke_fill=(0, 0, 0, 160))

        # convert back to RGB and save
        rgb = draw_canvas.convert("RGB")
        save_jpeg(rgb, destination, quality=85)


def resize_image(source: Path, destination: Path, max_edge: int, *, quality: int = 85) -> bool:
    """Resize `source` into `destination` with longest edge `max_edge`.

    If `destination` exists and is newer than `source` the resize is skipped
    and the function returns False. Otherwise the image is (re)generated and
    the function returns True if the output file was written.
    """
    try:
        if destination.exists():
            dest_mtime = destination.stat().st_mtime_ns
            src_mtime = source.stat().st_mtime_ns
            log.debug("resize_image mtime dest=%s src=%s", dest_mtime, src_mtime)
            if dest_mtime >= src_mtime:
                return False
    except Exception:
        # If we can't stat files for any reason, continue and attempt resize
        pass

    with Image.open(source) as image:
        copy = image.copy()
        copy.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
        return save_jpeg(copy, destination, quality=quality)


def build_avatar() -> None:
    if not HEADER_IMAGE_SOURCE.exists():
        raise FileNotFoundError(f"Header image not found: {HEADER_IMAGE_SOURCE}")

    with Image.open(HEADER_IMAGE_SOURCE) as image:
        for size, name in ((AVATAR_SIZE, "me.jpg"), (AVATAR_RETINA, "me@2x.jpg")):
            copy = image.copy()
            copy.thumbnail((size, size), Image.Resampling.LANCZOS)
            width, height = copy.size
            side = min(width, height)
            left = (width - side) // 2
            top = (height - side) // 2
            cropped = copy.crop((left, top, left + side, top + side))
            save_jpeg(cropped, ROOT / "images" / name, quality=88)


def deploy_image_variants(filename: str, target_ratio: float | None = None) -> None:
    source = ensure_image_source(filename)
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    dest = ROOT / "images" / filename
    resize_image(source, dest, DETAIL_MAX)

    # create a watermarked copy of the web-scale image (pad only the watermarked output)
    try:
        create_watermarked_image(dest, ROOT / "images" / "watermarked" / filename, target_ratio=target_ratio)
    except Exception:
        log.exception("Failed to create watermarked image for %s", filename)
        raise

    resize_image(source, ROOT / "images" / f"{stem}-mobile{suffix}", DETAIL_MOBILE_MAX)


def build_post_images(post: Post) -> None:
    # deploy hero first, then use its aspect ratio for other watermarked images
    deploy_image_variants(f"{post.slug}.jpg")
    try:
        with Image.open(ROOT / "images" / f"{post.slug}.jpg") as hero_im:
            hero_w, hero_h = hero_im.size
            hero_ratio = hero_w / hero_h if hero_h else None
    except Exception:
        log.exception("Failed to open hero image for post %s", post.slug)
        raise
    resize_image(
        ensure_source_image(post.slug),
        ROOT / "images" / "thumbnails" / f"{post.slug}.jpg",
        THUMB_MAX,
    )

    for image_name in extract_markdown_images(post.body_md):
        if image_name != f"{post.slug}.jpg":
            deploy_image_variants(image_name, target_ratio=hero_ratio)

    for slide_number, source in enumerate(carousel_image_files(post.slug), start=1):
        destination_dir = ROOT / "images" / "carousel" / post.slug
        resize_image(source, destination_dir / f"{slide_number}.jpg", DETAIL_MAX)
        resize_image(source, destination_dir / f"{slide_number}-mobile.jpg", DETAIL_MOBILE_MAX)

    for product in post.products or []:
        variants = product.get("variants")
        image_specs = variants if isinstance(variants, list) and variants else [product]
        for image_spec in image_specs:
            image_name = product_image_filename(image_spec.get("image"), post.slug)
            if image_name != f"{post.slug}.jpg":
                deploy_image_variants(image_name, target_ratio=hero_ratio)


def build_page_images(page: Page) -> None:
    for image_name in extract_markdown_images(page.body_md):
        deploy_image_variants(image_name)


def site_href(path: str) -> str:
    if not path.startswith("/"):
        path = "/" + path
    return path


def canonical_url(path: str) -> str:
    if not path or path == "/":
        return SITE_URL + "/"
    return f"{SITE_URL}/{path.lstrip('/')}"


def absolute_url(path: str) -> str:
    if path.startswith("http://") or path.startswith("https://"):
        return path
    if not path.startswith("/"):
        path = "/" + path
    return SITE_URL + path


def json_ld_script(data: dict) -> str:
    json_text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    json_text = json_text.replace("</script>", "<\\/script>")
    return f'<script type="application/ld+json">{json_text}</script>'


def page_json_ld(title: str, description: str, canonical: str) -> str:
    return json_ld_script(
        {
            "@context": "https://schema.org",
            "@type": "WebPage",
            "url": canonical,
            "name": title,
            "description": description,
            "inLanguage": "en",
            "publisher": {
                "@type": "Person",
                "name": AUTHOR_NAME,
            },
        }
    )


def creative_work_json_ld(
    title: str,
    description: str,
    canonical: str,
    image_url: str,
    post: Post,
) -> str:
    return json_ld_script(
        {
            "@context": "https://schema.org",
            "@type": "CreativeWork",
            "url": canonical,
            "headline": title,
            "description": description,
            "image": image_url,
            "author": {
                "@type": "Person",
                "name": AUTHOR_NAME,
            },
            "dateCreated": post.date,
            "genre": post.post_type,
            "keywords": ", ".join(post.tags),
            "inLanguage": "en",
        }
    )


def format_tag_label(tag: str) -> str:
    return tag.replace("-", " ")


def format_category_label(category: str) -> str:
    return " ".join(word[:1].upper() + word[1:] for word in category.replace("-", " ").split())


def slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def tag_slug(tag: str) -> str:
    return slugify(tag)


def tag_page_path(tag: str) -> str:
    return f"tags/{tag_slug(tag)}.html"


def collect_tags(posts: Iterable[Post]) -> list[str]:
    tags = {tag for post in posts for tag in post.tags}
    tags.update(post.post_type for post in posts)
    for post in posts:
        tags.update(post.media)
    return sorted(tags, key=str.lower)


def collect_types(posts: Iterable[Post]) -> list[str]:
    return sorted({post.post_type for post in posts}, key=str.lower)


def collect_media(posts: Iterable[Post]) -> list[str]:
    return sorted({media_name for post in posts for media_name in post.media}, key=str.lower)


def sort_for_home(posts: Iterable[Post]) -> list[Post]:
    pinned = [post for post in posts if post.pinned is not None]
    unpinned = [post for post in posts if post.pinned is None]
    pinned.sort(key=lambda post: (post.pinned, post.date), reverse=False)
    unpinned.sort(key=lambda post: post.date, reverse=True)
    return pinned + unpinned


def sort_for_index(posts: Iterable[Post]) -> list[Post]:
    return sorted(posts, key=lambda post: post.date, reverse=True)


def nav_items(
    tags: list[str],
    current: str | None,
    pages: Iterable[Page] | None = None,
    posts: Iterable[Post] | None = None,
) -> str:
    items = [("Home", site_href("/"), "home")]

    for post_type in collect_types(posts or []):
        label = format_category_label(post_type)
        href = site_href(f"/tags/{quote(tag_slug(post_type))}")
        items.append((label, href, f"type:{slugify(post_type)}"))

    for page in pages or []:
        if page.slug == "privacy":
            continue
        label = page.menu_title or page.slug
        href = site_href(f"/{page.slug}")
        items.append((label, href, f"page:{page.slug}"))

    parts: list[str] = []
    for label, href, key in items:
        current_attr = ' aria-current="page"' if current == key else ""
        parts.append(
            f'<li class="site-nav__item"><a href="{href}"{current_attr}>{escape(label)}</a></li>'
        )
    return "\n          ".join(parts)


def page_shell(
    *,
    title: str,
    description: str,
    body: str,
    tags: list[str],
    current_nav: str | None,
    canonical_path: str,
    pages: Iterable[Page] | None = None,
    posts: Iterable[Post] | None = None,
    og_type: str = "website",
    og_image: str | None = None,
    json_ld: str | None = None,
) -> str:
    css_href = site_href("/css/style.css")
    js_href = site_href("/js/site.js")
    avatar = site_href("/images/me.jpg")
    avatar_2x = site_href("/images/me@2x.jpg")
    home_href = site_href("/")
    canonical = canonical_url(canonical_path)
    og_image = absolute_url(og_image or avatar)
    json_ld = json_ld or page_json_ld(title, description, canonical)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{escape(title)}</title>
  <meta name="description" content="{escape(description)}">
  <meta name="robots" content="index, follow">
  <meta property="og:locale" content="en_GB">
  <meta property="og:type" content="{escape(og_type)}">
  <meta property="og:title" content="{escape(title)}">
  <meta property="og:description" content="{escape(description)}">
  <meta property="og:url" content="{escape(canonical)}">
  <meta property="og:site_name" content="{escape(SITE_NAME)}">
  <meta property="og:image" content="{escape(og_image)}">
  <link rel="canonical" href="{escape(canonical)}">
  <link rel="alternate" type="application/rss+xml" title="{escape(SITE_NAME)} feed" href="{escape(absolute_url(site_href('/feed.rss')))}">
  <meta name="keywords" content="artwork, illustration, printmaking, painting, drawing, ceramics, cyanotype, linocut, art portfolio">
  <meta name="author" content="{escape(AUTHOR_NAME)}">
  <link rel="stylesheet" href="{css_href}">
  <script src="{js_href}" defer></script>
  <script data-goatcounter="https://thomasguest.goatcounter.com/count" async src="//gc.zgo.at/count.js"></script>
  {json_ld}
</head>
<body>
  <header class="site-header">
    <div class="site-header__inner">
      <div class="site-brand">
        <a class="site-brand__home" href="{home_href}">
          <img class="site-brand__avatar" src="{avatar}" srcset="{avatar} 1x, {avatar_2x} 2x" width="{AVATAR_SIZE}" height="{AVATAR_SIZE}" alt="Portrait of {escape(AUTHOR_NAME)}">
          <span class="site-brand__name">{escape(SITE_HEADER_NAME)}</span>
        </a>
        <span class="site-brand__tagline">{escape(SITE_HEADER_TAGLINE)}</span>
      </div>
      <button class="nav-toggle" type="button" aria-expanded="false" aria-controls="site-nav">Menu</button>
      <nav class="site-nav" id="site-nav" aria-label="Primary">
        <ul class="site-nav__list">
          {nav_items(tags, current_nav, pages, posts)}
        </ul>
      </nav>
    </div>
  </header>
  <main class="site-main">
{body}
  </main>
    <footer class="site-footer">
        <div class="site-footer__inner">
            <div class="site-footer__identity">
                <span class="site-footer__name">{escape(FOOTER_NAME)}</span>
                <a href="mailto:{escape(AUTHOR_EMAIL)}">{escape(AUTHOR_EMAIL)}</a>
            </div>
            <div class="site-footer__links">
                <a href="{escape(INSTAGRAM_URL)}" target="_blank" rel="noopener noreferrer" class="instagram-link">
                <svg xmlns="http://www.w3.org" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <rect width="20" height="20" x="2" y="2" rx="5" ry="5"/>
                <path d="M16 11.37A4 4 0 1 1 12.63 8 4 4 0 0 1 16 11.37z"/>
                <line x1="17.5" x2="17.51" y1="6.5" y2="6.5"/>
                </svg>
                @thosguest
                </a>
                <a href="{escape(ETSY_URL)}" rel="noopener noreferrer" target="_blank">Etsy</a>
                <a href="{site_href('/privacy')}" class="privacy-link">Privacy</a>
            </div>
        </div>
    </footer>
</body>
</html>
"""


def thumbnail_grid(posts: Iterable[Post]) -> str:
    cards: list[str] = []
    for post in posts:
        href = site_href(f"/posts/{post.slug}")
        thumb = site_href(f"/images/thumbnails/{post.slug}.jpg")
        cards.append(
            f"""    <a class="thumb-grid__link" href="{href}">
      <img class="thumb-grid__image" src="{thumb}" alt="{escape(post.title)}" loading="lazy" width="{THUMB_MAX}" height="{THUMB_MAX}">
    </a>"""
        )
    if not cards:
        return '    <p>No work published yet.</p>'
    return "    <div class=\"thumb-grid\">\n" + "\n".join(cards) + "\n    </div>"


def build_index_switcher(posts: Iterable[Post], *, current_tag: str | None) -> str:
    items: list[tuple[str, str, str]] = []
    seen_tags: set[str] = set()
    for post in posts:
        for tag in post.tags:
            slug = tag_slug(tag)
            key = f"tag:{slug}"
            if key in seen_tags:
                continue
            seen_tags.add(key)
            href = site_href(f"/tags/{quote(slug)}")
            items.append((tag.lower(), href, key))

    parts: list[str] = []
    for label, href, key in sorted(items, key=lambda item: item[0]):
        current_attr = ' aria-current="page"' if key == current_tag else ""
        parts.append(
            f'<a class="index-switcher__button" href="{href}"{current_attr}>{escape(label)}</a>'
        )

    if not parts:
        return ""

    return '    <div class="index-switcher">\n      ' + "\n      ".join(parts) + "\n    </div>"


def build_index_page(
    posts: list[Post],
    tags: list[str],
    *,
    home: bool,
    pages: list[Page] | None = None,
) -> str:
    ordered = sort_for_home(posts) if home else sort_for_index(posts)
    title = SITE_NAME if home else "Archive"
    description = "Selected artwork by Thomas Guest." if home else "Artwork archive by Thomas Guest."
    heading = "" if home else '<h1 class="page-title">All work</h1>\n'
    body = f"{heading}{thumbnail_grid(ordered)}"
    home_markdown_path = PAGES_DIR / "index"
    if home and home_markdown_path.is_file():
        home_markdown = transform_text(read_text(home_markdown_path), "home page body")
        posts_by_slug = {post.slug: post for post in posts}
        image_index = 0

        def render_home_figure(match: re.Match[str]) -> str:
            nonlocal image_index
            requested_slug = match.group(1) or match.group(3)
            figure_slug = Path(requested_slug).stem
            post = posts_by_slug.get(figure_slug)
            if post is None:
                raise ValueError(
                    f"Home page FIGURE directive references unknown post '{requested_slug}'"
                )
            side = "right" if image_index % 2 else "left"
            image_index += 1
            href = site_href(f"/posts/{post.slug}")
            thumb = site_href(f"/images/thumbnails/{post.slug}.jpg")
            alt = (match.group(2) or post.title).strip()
            return (
                f'<figure class="home-page__image home-page__image--{side}">'
                f'<a href="{href}"><img src="{thumb}" alt="{escape(alt)}" '
                f'loading="lazy" width="{THUMB_MAX}" height="{THUMB_MAX}"></a>'
                f'</figure>'
            )

        home_markdown = HOME_IMAGE_SOURCE_RE.sub(render_home_figure, home_markdown)
        home_html = markdown.markdown(
            home_markdown,
            extensions=["extra", "smarty"],
            output_format="html5",
        )

        def mark_home_image(match: re.Match[str]) -> str:
            nonlocal image_index
            side = "right" if image_index % 2 else "left"
            image_index += 1
            return f'<figure class="home-page__image home-page__image--{side}">{match.group(1)}</figure>'

        home_html = HOME_IMAGE_PARAGRAPH_RE.sub(mark_home_image, home_html)
        body = f'<div class="page-content prose home-page">\n{embed_youtube_macros(home_html)}\n</div>'
    canonical_path = "/"
    canonical = canonical_url(canonical_path)
    return page_shell(
        title=title,
        description=description,
        body=body,
        tags=tags,
        current_nav="home" if home else None,
        canonical_path=canonical_path,
        pages=pages or [],
        posts=posts,
        og_type="website",
        og_image=site_href("/images/me.jpg"),
        json_ld=page_json_ld(title, description, canonical),
    )


def build_tag_page(tag: str, posts: list[Post], tags: list[str], pages: list[Page] | None = None) -> str:
    normalized_tag = tag.lower()
    matching = sort_for_index(
        post
        for post in posts
        if any(normalized_tag == item.lower() for item in post.tags)
        or post.post_type.lower() == normalized_tag
        or any(normalized_tag == item.lower() for item in post.media)
    )
    label = format_category_label(tag)
    body = f'    <h1 class="page-title">#{escape(label)}</h1>\n{thumbnail_grid(matching)}'
    canonical_path = f"tags/{quote(tag_slug(tag))}"
    canonical = canonical_url(canonical_path)
    return page_shell(
        title=f"{label} · {SITE_NAME}",
        description=f"Artwork tagged “{label}” by Thomas Guest.",
        body=body,
        tags=tags,
        current_nav=f"tag:{tag}",
        canonical_path=canonical_path,
        pages=pages or [],
        posts=posts,
        og_type="website",
        og_image=site_href("/images/me.jpg"),
        json_ld=page_json_ld(f"{label} · {SITE_NAME}", f"Artwork tagged “{label}” by Thomas Guest.", canonical),
    )


def build_post_page(
    post: Post,
    tags: list[str],
    pages: list[Page] | None = None,
    posts: list[Post] | None = None,
) -> str:
    image = site_href(f"/images/{post.slug}.jpg")
    image_mobile = site_href(f"/images/{post.slug}-mobile.jpg")
    product_figures: list[str] = []
    for product in post.products or []:
        name = str(product.get("name", "")).strip()
        variants = product.get("variants")
        image_specs = variants if isinstance(variants, list) and variants else [product]
        for image_spec in image_specs:
            image_filename = product_image_filename(image_spec.get("image"), post.slug)
            image_url = site_href(f"/images/{image_filename}")
            mobile_filename = f"{Path(image_filename).stem}-mobile{Path(image_filename).suffix}"
            mobile_url = site_href(f"/images/{mobile_filename}")
            label = str(image_spec.get("label", "")).strip()
            caption = f"{name}, {label}" if label else name
            product_figures.append(
                f'<figure class="artwork__media">'
                f'<picture><source media="(max-width: 768px)" srcset="{mobile_url}">'
                f'<img src="{image_url}" alt="{escape(caption)}" width="{DETAIL_MAX}" height="{DETAIL_MAX}"></picture>'
                f'<figcaption>{escape(caption)}</figcaption>'
                f'</figure>'
            )
    if len(product_figures) > 1:
        hero_media = f'<div class="artwork__media-gallery">{"".join(product_figures)}</div>'
    elif product_figures:
        hero_media = product_figures[0]
    else:
        hero_media = (
            f'<figure class="artwork__media"><picture>'
            f'<source media="(max-width: 768px)" srcset="{image_mobile}">'
            f'<img src="{image}" alt="{escape(post.title)}" width="{DETAIL_MAX}" height="{DETAIL_MAX}">'
            f'</picture></figure>'
        )
    purchase_buttons: list[str] = []
    edition_facts: list[str] = []
    products = post.products or []

    for product in products:
        name = str(product.get("name", "")).strip()
        variants = product.get("variants")
        purchase_options = variants if isinstance(variants, list) and variants else [product]
        edition = product.get("edition")
        if edition is None:
            edition = next(
                (option.get("edition") for option in purchase_options if option.get("edition") is not None),
                None,
            )
        availability_options = variants if isinstance(variants, list) and variants else [product]
        available_values = [
            int(option["available"])
            for option in availability_options
            if option.get("available") is not None
        ]
        total_available = sum(available_values) if available_values else None
        if edition is not None:
            available_label = str(total_available) if total_available is not None else "0"
            edition_facts.append(
                f"          <dt>Edition</dt>\n"
                f"          <dd>{escape(str(edition))}, {escape(available_label)} available</dd>"
            )

        for option in purchase_options:
            product_id = option.get("product_ID") or product.get("product_ID")
            price = str(option.get("price", product.get("price", ""))).strip()
            payment_url = str(option.get("payment_link_url", product.get("payment_link_url", ""))).strip()
            if not name or not price or not payment_url or (variants and not product_id):
                continue

            variant_label = str(option.get("label", "")).strip()
            button_name = f"{name}, {variant_label}" if variant_label else name
            label = f"Buy {button_name} · £{price}"

            purchase_buttons.append(
                f'<p class="artwork__etsy-wrap">'
                f'<a class="artwork__etsy-button" href="{escape(payment_url)}" rel="noopener noreferrer" target="_blank">'
                f'{escape(label)}</a></p>'
            )

    if post.sold_out:
        purchase_buttons = [
            '<p class="artwork__etsy-wrap"><span class="artwork__etsy-button artwork__etsy-button--sold" aria-disabled="true">Sold Out</span></p>'
        ]
    elif not purchase_buttons and post.purchase_url:
        purchase_buttons.append(
            f'<p class="artwork__etsy-wrap">'
            f'<a class="artwork__etsy-button" href="{escape(post.purchase_url)}" rel="noopener noreferrer" target="_blank">'
            f'{escape(post.purchase_label)}</a></p>'
        )

    purchase_button = "\n        ".join(purchase_buttons)
    edition_facts_html = "\n".join(dict.fromkeys(edition_facts))
    stripe_note = ""
    if not post.sold_out and ((products and purchase_buttons) or post.stripe_payment_url):
        stripe_note = (
            '<p class="artwork__payment-note">'
            'Free UK postage, dispatched within 2-3 days. Secure payment via Stripe. '
            'Full refund if not satisfied. Questions? '
            f'<a href="mailto:{escape(AUTHOR_EMAIL)}">Email me</a>'
            '</p>'
        )
    facet_links: list[str] = []
    seen_facets: set[str] = set()
    for facet in [post.post_type, *post.media, *post.tags]:
        key = tag_slug(facet)
        if key in seen_facets:
            continue
        seen_facets.add(key)
        facet_links.append(f'<li><a href="{site_href(f"/tags/{quote(key)}")}">{escape(format_tag_label(facet))}</a></li>')
    tag_links = "\n          ".join(facet_links)
    body = f"""    <article class="artwork">
            {hero_media}
      <aside class="artwork__aside">
        <h1 class="artwork__title">{escape(post.title)}</h1>
        <dl class="artwork__facts">
          <dt>Type</dt>
          <dd>{escape(post.post_type)}</dd>
          <dt>Media</dt>
          <dd>{escape(', '.join(post.media))}</dd>
          <dt>Size</dt>
          <dd>{escape(post.size)}</dd>
          <dt>Date</dt>
          <dd>{escape(post.date)}</dd>
          {edition_facts_html}
        </dl>
        {purchase_button}
        {stripe_note}
        <ul class="artwork__tags">
          {tag_links}
        </ul>
      </aside>
      <div class="artwork__body prose">
        {post.body_html}
      </div>
    </article>"""
    canonical_path = f"posts/{post.slug}"
    canonical = canonical_url(canonical_path)
    return page_shell(
        title=f"{post.title} · {SITE_NAME}",
        description=f"{post.title} — {post.post_type}. Artwork by Thomas Guest.",
        body=body,
        tags=tags,
        current_nav=None,
        canonical_path=canonical_path,
        pages=pages or [],
        posts=posts or [],
        og_type="article",
        og_image=image,
        json_ld=creative_work_json_ld(
            f"{post.title} · {SITE_NAME}",
            f"{post.title} — {post.post_type}. Artwork by Thomas Guest.",
            canonical,
            image,
            post,
        ),
    )


def build_page_page(page: Page, tags: list[str], pages: list[Page]) -> str:
    body = f"""    <article class=\"page\">
      <h1 class=\"page-title\">{escape(page.title)}</h1>
      <div class=\"page-content prose\">
        {page.body_html}
      </div>
    </article>"""
    return page_shell(
        title=f"{page.title} · {SITE_NAME}",
        description=page.description or f"{page.title} by Thomas Guest.",
        body=body,
        tags=tags,
        current_nav=f"page:{page.slug}",
        canonical_path=page.slug,
        pages=pages,
        posts=None,
    )


def rss_description_html(post: Post) -> str:
    html = post.body_html
    html = html.replace('src="/images/', f'src="{SITE_URL}/images/')
    html = html.replace('srcset="/images/', f'srcset="{SITE_URL}/images/')
    hero = (
        f'<p><img src="{SITE_URL}/images/{post.slug}.jpg" '
        f'alt="{xml_escape(post.title)}"></p>'
    )
    return hero + html


def build_rss(posts: list[Post]) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0">',
        "<channel>",
        f"<title>{xml_escape(SITE_NAME)}</title>",
        f"<link>{xml_escape(SITE_URL)}</link>",
        "<description>Selected artwork by Thomas Guest.</description>",
        "<language>en-gb</language>",
        f"<lastBuildDate>{datetime.now(timezone.utc).strftime('%a, %d %b %Y %H:%M:%S +0000')}</lastBuildDate>",
    ]

    for post in sort_for_index(posts):
        post_url = f"{SITE_URL}/posts/{post.slug}"
        description = rss_description_html(post)
        lines.extend(
            [
                "<item>",
                f"<title>{xml_escape(post.title)}</title>",
                f"<link>{xml_escape(post_url)}</link>",
                f'<guid isPermaLink="true">{xml_escape(post_url)}</guid>',
                f"<description><![CDATA[{description}]]></description>",
            ]
        )
        if post.tags:
            lines.append(f"<category>{xml_escape(post.tags[0])}</category>")
        lines.append("</item>")

    lines.extend(["</channel>", "</rss>", ""])
    return "\n".join(lines)


def build_sitemap(posts: list[Post], tags: list[str], pages: list[Page]) -> str:
    entries = [
        ("/", datetime.now(timezone.utc).strftime("%Y-%m-%d")),
        ("/feed.rss", datetime.now(timezone.utc).strftime("%Y-%m-%d")),
    ]
    for page in pages:
        entries.append((f"/{page.slug}", datetime.now(timezone.utc).strftime("%Y-%m-%d")))
    for tag in tags:
        entries.append((f"/tags/{tag_slug(tag)}", datetime.now(timezone.utc).strftime("%Y-%m-%d")))
    for post in posts:
        entries.append((f"/posts/{post.slug}", post.date))

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for path, date in entries:
        lines.extend(
            [
                "  <url>",
                f"    <loc>{xml_escape(SITE_URL + path)}</loc>",
                f"    <lastmod>{xml_escape(date)}</lastmod>",
                "  </url>",
            ]
        )
    lines.append("</urlset>")
    return "\n".join(lines)


def build_robots() -> str:
    return """User-agent: *
Allow: /
Sitemap: https://thomasguest.art/sitemap.xml
"""


def clean_stale_pages(active_slugs: set[str], active_tags: set[str]) -> None:
    stale_flat = ROOT / "about.html"
    if stale_flat.is_file():
        stale_flat.unlink()
        log.info("Removed stale page %s", stale_flat)

    posts_dir = ROOT / "posts"
    if posts_dir.exists():
        for path in posts_dir.iterdir():
            if path.is_file() and path.suffix == ".html":
                path.unlink()
                log.info("Removed stale page %s", path)
            elif path.is_dir() and path.name not in active_slugs:
                shutil.rmtree(path)
                log.info("Removed stale post directory %s", path)

    tags_dir = ROOT / "tags"
    if tags_dir.exists():
        for path in tags_dir.iterdir():
            if path.is_file() and path.suffix == ".html":
                path.unlink()
                log.info("Removed stale page %s", path)
            elif path.is_dir() and path.name not in active_tags:
                shutil.rmtree(path)
                log.info("Removed stale tag directory %s", path)



def main() -> None:
    posts = load_posts()
    tags = collect_tags(posts)
    pages = load_pages()

    update_spell_check_state(posts)
    build_avatar()

    for post in posts:
        build_post_images(post)

    for page in pages:
        build_page_images(page)

    write_text(ROOT / "index.html", build_index_page(posts, tags, home=True, pages=pages))
    write_text(ROOT / "feed.rss", build_rss(posts))
    write_text(ROOT / "sitemap.xml", build_sitemap(posts, tags, pages))
    write_text(ROOT / "robots.txt", build_robots())

    active_slugs = {post.slug for post in posts}
    active_tags = set(tags)
    clean_stale_pages(active_slugs, active_tags)

    for page in pages:
        write_text(ROOT / f"{page.slug}.html", build_page_page(page, tags, pages))

    for post in posts:
        write_text(ROOT / "posts" / f"{post.slug}.html", build_post_page(post, tags, pages=pages, posts=posts))

    for tag in tags:
        write_text(ROOT / tag_page_path(tag), build_tag_page(tag, posts, tags, pages=pages))

    log.info("Built %d post(s), %d tag page(s), %d content page(s)", len(posts), len(tags), len(pages))


if __name__ == "__main__":
    main()
