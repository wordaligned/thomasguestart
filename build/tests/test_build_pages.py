import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
BUILD_MODULE_PATH = ROOT / "build" / "build.py"
PIN_MODULE_PATH = ROOT / "build" / "pin.py"

spec = importlib.util.spec_from_file_location("build_script", BUILD_MODULE_PATH)
assert spec and spec.loader
build_script = importlib.util.module_from_spec(spec)
import sys

sys.modules[spec.name] = build_script
spec.loader.exec_module(build_script)

pin_spec = importlib.util.spec_from_file_location("pin_script", PIN_MODULE_PATH)
assert pin_spec and pin_spec.loader
pin_script = importlib.util.module_from_spec(pin_spec)
sys.modules[pin_spec.name] = pin_script
pin_spec.loader.exec_module(pin_script)


class BuildPagesTests(unittest.TestCase):
    def test_about_page_is_parsed_from_build_pages(self) -> None:
        page = build_script.parse_page(ROOT / "build" / "pages" / "about")

        self.assertEqual(page.slug, "about")
        self.assertEqual(page.title, "About Me")
        self.assertEqual(page.menu_title, "About")
        self.assertIn("Thomas Guest", page.body_html)

    def test_nav_items_include_generated_pages(self) -> None:
        page = build_script.Page(
            slug="about",
            title="About Me",
            menu_title="About",
            description="About Thomas Guest",
            body_md="",
            body_html="",
            source_path=ROOT / "build" / "pages" / "about",
            content_hash="abc",
        )

        html = build_script.nav_items([], "page:about", [page], [build_script.Post(
            slug="example",
            title="Example",
            post_type="Print",
            media=["Linocut"],
            size="10x10",
            date="2026",
            tags=["print"],
            pinned=None,
            body_md="",
            body_html="",
            source_path=ROOT / "build" / "posts" / "example",
            content_hash="abc",
        )])

        self.assertIn('/about', html)
        self.assertIn('about', html)
        self.assertNotIn('About Me', html)

    def test_home_page_navbar_includes_generated_pages(self) -> None:
        page = build_script.Page(
            slug="about",
            title="About Me",
            menu_title="About",
            description="About Thomas Guest",
            body_md="",
            body_html="",
            source_path=ROOT / "build" / "pages" / "about",
            content_hash="abc",
        )

        html = build_script.build_index_page([
            build_script.Post(
                slug="example",
                title="Example",
                post_type="Print",
                media=["Linocut"],
                size="10x10",
                date="2026",
                tags=["print"],
                pinned=None,
                body_md="",
                body_html="",
                source_path=ROOT / "build" / "posts" / "example",
                content_hash="abc",
            )
        ], [], home=True, pages=[page])

        self.assertIn('/about', html)
        self.assertIn('About', html)

    def test_home_page_uses_markdown_source_and_keeps_shared_shell(self) -> None:
        figure_slugs = [
            "toad-and-dandelion-mandala",
            "flock-of-seagulls",
            "komodo",
            "praying-mantis",
            "seaweed-and-mermaids-purses-cyanotypes-2",
            "lloyd-and-leo",
        ]
        posts = [
            build_script.Post(
                slug=slug,
                title=slug.replace("-", " ").title(),
                post_type="Print",
                media=["Ink"],
                size="A4",
                date="2026",
                tags=["print"],
                pinned=None,
                body_md="",
                body_html="",
                source_path=ROOT / "build" / "posts" / slug,
                content_hash="abc",
            )
            for slug in figure_slugs
        ]
        html = build_script.build_index_page(posts, [], home=True, pages=[])

        self.assertIn("Thank you for visiting my online studio", html)
        self.assertIn("<h2>Repeat Prints</h2>", html)
        self.assertIn('class="home-page__image home-page__image--left"', html)
        self.assertIn('class="home-page__image home-page__image--right"', html)
        self.assertIn('href="/posts/komodo"', html)
        self.assertIn('src="/images/thumbnails/komodo.jpg"', html)
        self.assertNotIn('class="thumb-grid"', html)
        self.assertIn('class="site-header"', html)
        self.assertIn('class="site-footer"', html)

    def test_index_markdown_is_not_loaded_as_regular_page(self) -> None:
        self.assertNotIn("index", [page.slug for page in build_script.load_pages()])

    def test_nav_items_include_post_types(self) -> None:
        html = build_script.nav_items([], "home", [], [
            build_script.Post(
                slug="print-example",
                title="Print Example",
                post_type="Print",
                media=["Linocut"],
                size="10x10",
                date="2026",
                tags=["print"],
                pinned=None,
                body_md="",
                body_html="",
                source_path=ROOT / "build" / "posts" / "print-example",
                content_hash="abc",
            ),
            build_script.Post(
                slug="ceramic-example",
                title="Ceramic Example",
                post_type="Ceramic",
                media=["Terracotta"],
                size="10x10",
                date="2026",
                tags=["ceramic"],
                pinned=None,
                body_md="",
                body_html="",
                source_path=ROOT / "build" / "posts" / "ceramic-example",
                content_hash="abc",
            ),
        ])

        self.assertIn('Print', html)
        self.assertIn('Ceramic', html)
        self.assertIn('/tags/print', html)
        self.assertIn('/tags/ceramic', html)

    def test_post_detail_navbar_matches_index_navbar(self) -> None:
        post = build_script.Post(
            slug="example",
            title="Example",
            post_type="Print",
            media=["Linocut"],
            size="10x10",
            date="2026",
            tags=["print"],
            pinned=None,
            body_md="",
            body_html="",
            source_path=ROOT / "build" / "posts" / "example",
            content_hash="abc",
        )

        html = build_script.build_post_page(
            post,
            [],
            pages=[],
            posts=[post],
        )

        self.assertIn('Print', html)
        self.assertIn('Linocut', html)

    def test_post_detail_page_has_no_shared_header_switcher(self) -> None:
        post = build_script.Post(
            slug="example",
            title="Example",
            post_type="Print",
            media=["Linocut"],
            size="10x10",
            date="2026",
            tags=["print"],
            pinned=None,
            body_md="",
            body_html="",
            source_path=ROOT / "build" / "posts" / "example",
            content_hash="abc",
        )
        other = build_script.Post(
            slug="other",
            title="Other",
            post_type="Ceramic",
            media=["Terracotta"],
            size="10x10",
            date="2026",
            tags=["ceramic"],
            pinned=None,
            body_md="",
            body_html="",
            source_path=ROOT / "build" / "posts" / "other",
            content_hash="abc",
        )

        html = build_script.build_post_page(post, [], pages=[], posts=[post, other])

        self.assertNotIn('index-switcher', html)
        self.assertIn('artwork__tags', html)

    def test_parse_post_supports_type_and_media_headers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "example-post"
            path.write_text(
                "Title: Example\n"
                "Type: Print\n"
                "Media: Linocut, woodcut\n"
                "Size: 10x10\n"
                "Date: 2026\n"
                "Tags: print, woodcut\n"
                "-----\n\n"
                "Body",
                encoding="utf-8",
            )

            post = build_script.parse_post(path)

        self.assertEqual(post.post_type, "Print")
        self.assertEqual(post.media, ["Linocut", "woodcut"])

    def test_parse_post_supports_etsy_listing_header(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "etsy-post"
            path.write_text(
                "Title: Example\n"
                "Type: Print\n"
                "Media: Linocut\n"
                "Size: 10x10\n"
                "Date: 2026\n"
                "Tags: print\n"
                "Etsy: 123456789\n"
                "-----\n\n"
                "Body",
                encoding="utf-8",
            )

            post = build_script.parse_post(path)

        self.assertEqual(post.etsy_listing_id, "123456789")
        self.assertEqual(post.etsy_url, "https://www.etsy.com/listing/123456789")

    def test_parse_post_supports_stripe_payment_header(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "stripe-post"
            path.write_text(
                "Title: Cards\n"
                "Type: cards\n"
                "Media: card, ink\n"
                "Size: A5\n"
                "Date: 2026\n"
                "Tags: cards, linocut\n"
                "Stripe: https://buy.stripe.com/example \"Buy for £9, free UK postage\"\n"
                "-----\n\n"
                "Body",
                encoding="utf-8",
            )

            post = build_script.parse_post(path)

        self.assertEqual(post.stripe_payment_url, "https://buy.stripe.com/example")
        self.assertEqual(post.purchase_url, "https://buy.stripe.com/example")
        self.assertEqual(post.stripe_button_label, "Buy for £9, free UK postage")
        self.assertEqual(post.purchase_label, "Buy for £9, free UK postage")

    def test_parse_post_supports_sold_header(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "sold-post"
            path.write_text(
                "Title: Sold Example\n"
                "Type: Cyanotype\n"
                "Media: Cyanotype\n"
                "Size: A4\n"
                "Date: 2026\n"
                "Tags: cyanotype\n"
                "Sold: listing-id\n"
                "-----\n\nBody",
                encoding="utf-8",
            )

            post = build_script.parse_post(path)

        self.assertTrue(post.sold_out)

    def test_carousel_macro_renders_numbered_responsive_slides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            carousel_dir = Path(tmp_dir) / "carousel"
            source_dir = carousel_dir / "example-post"
            source_dir.mkdir(parents=True)
            for number in (10, 2, 1):
                (source_dir / f"{number}.jpg").touch()

            with patch.object(build_script, "CAROUSEL_DIR", carousel_dir):
                html = build_script.embed_carousel_macros(
                    "<p>Before</p><p>[[CAROUSEL]]</p><p>After</p>",
                    "example-post",
                    "Example Post",
                )

        self.assertIn("post-carousel__viewport", html)
        self.assertIn('src="/images/carousel/example-post/1.jpg"', html)
        self.assertIn('src="/images/carousel/example-post/2.jpg"', html)
        self.assertIn('src="/images/carousel/example-post/3.jpg"', html)
        self.assertIn('srcset="/images/carousel/example-post/1-mobile.jpg"', html)
        self.assertIn('data-carousel-prev', html)
        self.assertIn('data-carousel-next', html)
        self.assertIn('data-carousel-dot="2"', html)
        self.assertIn("Slide 1 of 3", html)
        self.assertLess(html.index("example-post/1.jpg"), html.index("example-post/2.jpg"))
        self.assertLess(html.index("example-post/2.jpg"), html.index("example-post/3.jpg"))

    def test_carousel_macro_requires_numbered_slides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            with patch.object(build_script, "CAROUSEL_DIR", Path(tmp_dir)):
                with self.assertRaises(FileNotFoundError):
                    build_script.embed_carousel_macros("<p>[[CAROUSEL]]</p>", "missing", "Missing")

    def test_pin_script_supports_listing_mode(self) -> None:
        with patch.object(pin_script, "read_config", return_value={"access_token": "secret"}), \
             patch.object(pin_script, "list_pins", return_value=[{"id": "abc", "title": "Example", "link": "https://thomasguest.art/posts/example"}]):
            rc = pin_script.main(["pin.py", "--list"])

        self.assertEqual(rc, 0)

    def test_build_pin_description_includes_media_size_and_body(self) -> None:
        description = pin_script.build_pin_description(
            "Example",
            ["Linocut", "Woodcut"],
            "10x10",
            "This is the body text.\n\nIt has two paragraphs.",
            "123456789",
        )

        self.assertIn("Media: Linocut, Woodcut", description)
        self.assertIn("Size: 10x10", description)
        self.assertIn("This artwork is available for sale on Etsy.", description)
        self.assertIn("Original artwork and prints by Thomas Guest.", description)
        self.assertIn("This is the body text.", description)
        self.assertIn("It has two paragraphs.", description)

    def test_build_pin_description_truncates_to_under_800_chars(self) -> None:
        description = pin_script.build_pin_description(
            "Example",
            ["Linocut"],
            "10x10",
            "A " * 500,
            None,
        )

        self.assertLess(len(description), 800)

    def test_main_skips_creating_existing_pin_by_link(self) -> None:
        source_path = ROOT / "build" / "posts" / "alan"

        with patch.object(pin_script, "read_config", return_value={"access_token": "secret", "board_id": "board-123"}), \
             patch.object(pin_script, "list_pins", return_value=[{"id": "pin-123", "link": "https://thomasguest.art/posts/alan"}]), \
             patch.object(pin_script, "parse_post_source", return_value=(
                 {"title": "Alan", "type": "Print", "media": "Linocut", "size": "10x10", "tags": "print"},
                 "Body text",
             )), \
             patch.object(pin_script, "create_pin") as create_pin:
            rc = pin_script.main(["pin.py", str(source_path)])

        self.assertEqual(rc, 0)
        create_pin.assert_not_called()

    def test_main_limits_images_to_five(self) -> None:
        source_path = ROOT / "build" / "posts" / "alan"

        markdown = "\n".join(f"![img {i}](/images/alan-{i}.jpg)" for i in range(8))

        with patch.object(pin_script, "read_config", return_value={"access_token": "secret", "board_id": "board-123"}), \
             patch.object(pin_script, "list_pins", return_value=[]), \
             patch.object(pin_script, "parse_post_source", return_value=(
                 {"title": "Alan", "type": "Print", "media": "Linocut", "size": "10x10", "tags": "print"},
                 markdown,
             )), \
             patch.object(pin_script, "create_pin", return_value={"id": "pin-created"}) as create_pin:
            rc = pin_script.main(["pin.py", str(source_path)])

        self.assertEqual(rc, 0)
        self.assertEqual(len(create_pin.call_args[0][0]["media_source"]["items"]), 5)

    def test_parse_post_embeds_youtube_short_links_in_html(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "youtube-post"
            path.write_text(
                "Title: Example\n"
                "Type: Print\n"
                "Media: Linocut\n"
                "Size: 10x10\n"
                "Date: 2026\n"
                "Tags: print\n"
                "-----\n\n"
                "Body\n\n"
                "[[YOUTUBE https://youtube.com/shorts/U2mcRUFw4ec]]",
                encoding="utf-8",
            )

            post = build_script.parse_post(path)

        self.assertIn('https://www.youtube.com/embed/U2mcRUFw4ec', post.body_html)
        self.assertIn('playsinline=1', post.body_html)
        self.assertIn('<iframe', post.body_html)

    def test_post_detail_page_renders_prominent_etsy_button(self) -> None:
        post = build_script.Post(
            slug="example",
            title="Example",
            post_type="Print",
            media=["Linocut"],
            size="10x10",
            date="2026",
            tags=["print"],
            pinned=None,
            body_md="",
            body_html="",
            source_path=ROOT / "build" / "posts" / "example",
            content_hash="abc",
            etsy_listing_id="123456789",
        )

        html = build_script.build_post_page(post, [], pages=[], posts=[post])

        self.assertIn('href="https://www.etsy.com/listing/123456789"', html)
        self.assertIn('target="_blank"', html)
        self.assertIn('artwork__etsy-button', html)
        self.assertNotIn("Secure payment via Stripe", html)

    def test_post_detail_page_renders_stripe_button(self) -> None:
        post = build_script.Post(
            slug="stripe-example",
            title="Stripe Example",
            post_type="Cards",
            media=["Card"],
            size="A5",
            date="2026",
            tags=["cards"],
            pinned=None,
            body_md="",
            body_html="",
            source_path=ROOT / "build" / "posts" / "stripe-example",
            content_hash="abc",
            stripe_payment_url="https://buy.stripe.com/example",
            stripe_button_label="Buy for £9, free UK postage",
        )

        html = build_script.build_post_page(post, [], pages=[], posts=[post])

        self.assertIn('href="https://buy.stripe.com/example"', html)
        self.assertIn('>Buy for £9, free UK postage</a>', html)
        self.assertIn("Free UK postage, dispatched within 2-3 days. Secure payment via Stripe. Full refund if not satisfied. Questions?", html)
        self.assertIn('href="mailto:thomas.guest@gmail.com">Email me</a>', html)

    def test_post_detail_page_renders_multiple_catalog_products(self) -> None:
        post = build_script.Post(
            slug="oxwich-eel-cards",
            title="Oxwich Eel Cards",
            post_type="Cards",
            media=["Card"],
            size="A6",
            date="2026",
            tags=["cards"],
            pinned=None,
            body_md="",
            body_html="",
            source_path=ROOT / "build" / "posts" / "oxwich-eel-cards",
            content_hash="abc",
            products=[
                {"name": "Oxwich eel greetings cards, set of 2", "price": "7", "payment_link_url": "https://buy.stripe.com/set2"},
                {"name": "Oxwich eel cards, set of 4", "price": "12", "payment_link_url": "https://buy.stripe.com/set4"},
            ],
        )

        html = build_script.build_post_page(post, [], pages=[], posts=[post])

        self.assertIn('href="https://buy.stripe.com/set2"', html)
        self.assertIn('>Buy Oxwich eel greetings cards, set of 2 · £7</a>', html)
        self.assertIn('href="https://buy.stripe.com/set4"', html)
        self.assertIn('>Buy Oxwich eel cards, set of 4 · £12</a>', html)

    def test_catalog_variants_render_hero_figures_with_captions(self) -> None:
        post = build_script.Post(
            slug="komodo",
            title="Komodo Woodcut",
            post_type="Print",
            media=["Woodcut"],
            size="A3",
            date="2026",
            tags=["print"],
            pinned=None,
            body_md="",
            body_html="",
            source_path=ROOT / "build" / "posts" / "komodo",
            content_hash="abc",
            products=[{
                "name": "Komodo print",
                "edition": 25,
                "variants": [
                    {
                        "label": "Kitakata paper, burnt umber ink",
                        "image": "komodo-kitakata-burnt-umber",
                        "price": "75",
                        "available": 8,
                        "product_ID": "prod-variant-a",
                        "payment_link_url": "https://buy.stripe.com/variant-a",
                    },
                    {
                        "label": "Wenzhou paper, black ink",
                        "image": "komodo-wenzhou-black",
                        "price": "75",
                        "available": 5,
                        "product_ID": "prod-variant-b",
                        "payment_link_url": "https://buy.stripe.com/variant-b",
                    },
                ],
            }],
        )

        html = build_script.build_post_page(post, [], pages=[], posts=[post])

        self.assertIn('class="artwork__media-gallery"', html)
        self.assertIn('src="/images/komodo-kitakata-burnt-umber.jpg"', html)
        self.assertIn("Komodo print, Kitakata paper, burnt umber ink", html)
        self.assertIn('src="/images/komodo-wenzhou-black.jpg"', html)
        self.assertIn("Komodo print, Wenzhou paper, black ink", html)
        self.assertIn('href="https://buy.stripe.com/variant-a"', html)
        self.assertIn('>Buy Komodo print, Kitakata paper, burnt umber ink · £75</a>', html)
        self.assertIn('href="https://buy.stripe.com/variant-b"', html)
        self.assertIn('>Buy Komodo print, Wenzhou paper, black ink · £75</a>', html)
        self.assertIn("<dd>25, 13 available</dd>", html)
        self.assertEqual(html.count("<dt>Edition</dt>"), 1)

    def test_single_catalog_product_renders_named_hero_figure(self) -> None:
        post = build_script.Post(
            slug="angel-fish-cards",
            title="Angel fish cards",
            post_type="Cards",
            media=["Card"],
            size="A6",
            date="2026",
            tags=["cards"],
            pinned=None,
            body_md="",
            body_html="",
            source_path=ROOT / "build" / "posts" / "angel-fish-cards",
            content_hash="abc",
            products=[{"name": "3 angel fish cards"}],
        )

        html = build_script.build_post_page(post, [], pages=[], posts=[post])

        self.assertIn('<figure class="artwork__media">', html)
        self.assertIn('src="/images/angel-fish-cards.jpg"', html)
        self.assertIn("<figcaption>3 angel fish cards</figcaption>", html)

    def test_uncatalogued_post_keeps_legacy_hero_image(self) -> None:
        post = build_script.Post(
            slug="legacy-post",
            title="Legacy Post",
            post_type="Print",
            media=["Ink"],
            size="A4",
            date="2026",
            tags=["print"],
            pinned=None,
            body_md="",
            body_html="",
            source_path=ROOT / "build" / "posts" / "legacy-post",
            content_hash="abc",
        )

        html = build_script.build_post_page(post, [], pages=[], posts=[post])

        self.assertIn('src="/images/legacy-post.jpg"', html)
        self.assertNotIn("<figcaption>", html)

    def test_products_for_slug_includes_products_without_payment_link(self) -> None:
        with patch.object(
            build_script,
            "read_json",
            return_value={"products": [{"slug": "komodo", "name": "Komodo print", "variants": []}]},
        ):
            products = build_script.products_for_slug("komodo")

        self.assertEqual(len(products), 1)

    def test_post_detail_page_renders_catalog_edition_availability(self) -> None:
        post = build_script.Post(
            slug="edition-example",
            title="Edition Example",
            post_type="Print",
            media=["Tetrapak"],
            size="10x10",
            date="2026",
            tags=["print"],
            pinned=None,
            body_md="",
            body_html="",
            source_path=ROOT / "build" / "posts" / "edition-example",
            content_hash="abc",
            products=[{"name": "Limited print", "price": "40", "edition": 8, "available": 6, "payment_link_url": "https://buy.stripe.com/edition"}],
        )

        html = build_script.build_post_page(post, [], pages=[], posts=[post])

        self.assertIn("<dt>Edition</dt>", html)
        self.assertIn("<dd>8, 6 available</dd>", html)
        self.assertIn('>Buy Limited print · £40</a>', html)

    def test_sold_post_shows_non_linked_sold_out_button(self) -> None:
        post = build_script.Post(
            slug="sold-example",
            title="Sold Example",
            post_type="Cyanotype",
            media=["Cyanotype"],
            size="A4",
            date="2026",
            tags=["cyanotype"],
            pinned=None,
            body_md="",
            body_html="",
            source_path=ROOT / "build" / "posts" / "sold-example",
            content_hash="abc",
            products=[{"name": "Example", "price": "40", "payment_link_url": "https://buy.stripe.com/sold"}],
            sold_out=True,
        )

        html = build_script.build_post_page(post, [], pages=[], posts=[post])

        self.assertIn('aria-disabled="true">Sold Out</span>', html)
        self.assertNotIn('href="https://buy.stripe.com/sold"', html)
        self.assertNotIn("Secure payment via Stripe", html)

    def test_source_posts_use_type_and_media_headers(self) -> None:
        post_paths = sorted((ROOT / "build" / "posts").iterdir())
        for path in post_paths:
            if not path.is_file() or path.name.startswith(".") or path.name.endswith("~"):
                continue
            raw = path.read_text(encoding="utf-8")
            self.assertIn("Type:", raw)
            self.assertIn("Media:", raw)
            self.assertNotIn("Medium:", raw)

    def test_switcher_does_not_repeat_identical_labels(self) -> None:
        html = build_script.build_index_switcher(
            [
                build_script.Post(
                    slug="cyanotype-example",
                    title="Cyanotype Example",
                    post_type="Cyanotype",
                    media=["Cyanotype"],
                    size="10x10",
                    date="2026",
                    tags=["cyanotype"],
                    pinned=None,
                    body_md="",
                    body_html="",
                    source_path=ROOT / "build" / "posts" / "cyanotype-example",
                    content_hash="abc",
                )
            ],
            current_tag=None,
        )

        self.assertEqual(html.count('/tags/cyanotype'), 1)

    def test_spaced_values_use_slugified_links(self) -> None:
        post = build_script.Post(
            slug="example",
            title="Example",
            post_type="life drawing",
            media=["brown paper"],
            size="10x10",
            date="2026",
            tags=["brown paper"],
            pinned=None,
            body_md="",
            body_html="",
            source_path=ROOT / "build" / "posts" / "example",
            content_hash="abc",
        )

        html = build_script.build_index_switcher([post], current_tag=None)
        self.assertIn('/tags/brown-paper', html)
        self.assertNotIn('/type/life-drawing', html)
        self.assertNotIn('/media/brown-paper', html)

    def test_tag_links_and_filenames_use_slugified_paths(self) -> None:
        self.assertEqual(build_script.tag_slug("life drawing"), "life-drawing")
        self.assertEqual(build_script.tag_page_path("life drawing"), "tags/life-drawing.html")

        post = build_script.Post(
            slug="example",
            title="Example",
            post_type="Print",
            media=["Linocut"],
            size="10x10",
            date="2026",
            tags=["life drawing"],
            pinned=None,
            body_md="",
            body_html="",
            source_path=ROOT / "build" / "posts" / "example",
            content_hash="abc",
        )

        html = build_script.build_post_page(post, [], pages=[], posts=[post])
        self.assertIn('/tags/life-drawing', html)
        self.assertNotIn('/tags/life%20drawing', html)

    def test_type_values_create_tag_pages(self) -> None:
        post = build_script.Post(
            slug="example",
            title="Example",
            post_type="life drawing",
            media=["Linocut"],
            size="10x10",
            date="2026",
            tags=["other"],
            pinned=None,
            body_md="",
            body_html="",
            source_path=ROOT / "build" / "posts" / "example",
            content_hash="abc",
        )

        tag_html = build_script.build_tag_page("life drawing", [post], ["life drawing"], pages=[])
        self.assertIn('Example', tag_html)
        self.assertIn('/posts/example', tag_html)

    def test_collect_tags_includes_types_and_media(self) -> None:
        post = build_script.Post(
            slug="example",
            title="Example",
            post_type="life drawing",
            media=["brown paper", "pastel"],
            size="10x10",
            date="2026",
            tags=["pose"],
            pinned=None,
            body_md="",
            body_html="",
            source_path=ROOT / "build" / "posts" / "example",
            content_hash="abc",
        )

        facets = build_script.collect_tags([post])
        self.assertIn("life drawing", facets)
        self.assertIn("brown paper", facets)
        self.assertIn("pastel", facets)

    def test_post_detail_page_includes_type_and_media_buttons(self) -> None:
        post = build_script.Post(
            slug="example",
            title="Example",
            post_type="life drawing",
            media=["brown paper", "pastel"],
            size="10x10",
            date="2026",
            tags=["pose"],
            pinned=None,
            body_md="",
            body_html="",
            source_path=ROOT / "build" / "posts" / "example",
            content_hash="abc",
        )

        html = build_script.build_post_page(post, [], pages=[], posts=[post])
        self.assertIn('/tags/life-drawing', html)
        self.assertIn('/tags/brown-paper', html)
        self.assertIn('/tags/pastel', html)

    def test_post_detail_page_deduplicates_facet_buttons(self) -> None:
        post = build_script.Post(
            slug="example",
            title="Example",
            post_type="cyanotype",
            media=["cyanotype"],
            size="10x10",
            date="2026",
            tags=["cyanotype"],
            pinned=None,
            body_md="",
            body_html="",
            source_path=ROOT / "build" / "posts" / "example",
            content_hash="abc",
        )

        html = build_script.build_post_page(post, [], pages=[], posts=[post])
        self.assertEqual(html.split('artwork__tags', 1)[1].count('/tags/cyanotype'), 1)

    def test_page_images_are_processed_like_post_images(self) -> None:
        page = build_script.Page(
            slug="about",
            title="About Me",
            menu_title=None,
            description="About Thomas Guest",
            body_md="![hello](/images/about.jpg)",
            body_html="",
            source_path=ROOT / "build" / "pages" / "about",
            content_hash="abc",
        )

        with patch.object(build_script, "deploy_image_variants") as deploy_mock:
            build_script.build_page_images(page)

        deploy_mock.assert_called_once_with("about.jpg")

    def test_save_jpeg_skips_rewriting_identical_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "output.jpg"
            image = build_script.Image.new("RGB", (20, 20), "white")

            first_written = build_script.save_jpeg(image, path, quality=85)
            first_bytes = path.read_bytes()
            first_mtime = path.stat().st_mtime_ns

            second_written = build_script.save_jpeg(image, path, quality=85)

            self.assertTrue(first_written)
            self.assertFalse(second_written)
            self.assertEqual(path.read_bytes(), first_bytes)
            self.assertEqual(path.stat().st_mtime_ns, first_mtime)

    def test_resize_image_skips_when_target_is_newer_than_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            source = Path(tmp_dir) / "source.jpg"
            target = Path(tmp_dir) / "target.jpg"
            source_image = build_script.Image.new("RGB", (100, 100), "white")
            source_image.save(source, format="JPEG", quality=85)
            target_image = build_script.Image.new("RGB", (100, 100), "black")
            target_image.save(target, format="JPEG", quality=85)

            newer_time = source.stat().st_mtime_ns + 10_000
            old_time = target.stat().st_mtime_ns - 10_000
            import os
            os.utime(source, ns=(old_time, old_time))
            os.utime(target, ns=(newer_time, newer_time))

            original = target.read_bytes()
            self.assertFalse(build_script.resize_image(source, target, 50))
            self.assertEqual(target.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
