#!/usr/bin/env python3
"""
Create/update Stripe products, prices and Payment Links from products.json.

Usage:
    export STRIPE_API_KEY=sk_test_...        # or a restricted key (rk_test_...)
    python stripe_sync.py                             # everything
    python stripe_sync.py seagull-cards               # every entry with that slug
    python stripe_sync.py -i products.out.json -o products.out.json   # re-run
    python stripe_sync.py --collect-consent           # add promo-email checkbox

Requires: pip install -U "stripe>=8"

Identity:
  * Slugs are NOT unique (they're keys to your static site). Entries are
    matched to Stripe objects purely by their stored product_ID / price_ID /
    payment_link_ID. An entry with no product_ID always gets a NEW product,
    so keep feeding the output file back in as the input.

Behaviour:
  * Product missing        -> created
  * Product exists         -> name/description/image updated if changed
  * Price changed          -> NEW price created, set as default, old one archived
  * Payment Link missing,
    inactive, or price changed -> NEW link created, old one deactivated
  * available == 0         -> link deactivated (sold out)
  * --collect-consent      -> promotional-email consent checkbox on the links
                              (created with it, or existing links updated)

Variants (same print, different mount/paper/price):
  * Give a product a "variants" list. Each variant needs a "label" and "price";
    it inherits everything else from the parent (description, image, edition,
    shipping, max_quantity) unless it overrides it. Each variant becomes its
    own Stripe product named "<name> (<label>)" (or the variant's own "name"),
    with its own price and Payment Link, because a link can only sell one price.
  * "available" is per variant and is NOT inherited. Stripe can't share one
    stock count across links, so a limited edition sold in several variants can
    be oversold unless you split the stock by hand.
  * IDs are written into each variant in the output file.

Images:
  * product["image"] if given, else the slug. A bare name with no folder or
    extension ("komodo-wenzhou-black") means images/<name>-mobile.jpg; a path
    ("images/foo.jpg") is used as written.
  * The file must exist locally (checked before anything is sent to Stripe).
    Stripe needs a public URL, so the path is mapped onto --image-base-url
    (default https://thomasguest.art/images): "images/foo.jpg" ->
    <base>/foo.jpg. A full http(s) URL in "image" is used as-is.

Output is the input schema with product_ID, price_ID, payment_link_ID and
payment_link_url filled in. Test-mode and live-mode IDs are different, so keep
separate files for each.
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import quote

import stripe

CURRENCY = "gbp"
COUNTRIES = ["GB"]
TAX_CODE = "txcd_99999999"  # "General - Tangible Goods"
DEFAULT_MAX_QTY = 10  # max quantity a buyer can choose (editions default to 1)
ID_KEYS = ("product_ID", "price_ID", "payment_link_ID", "payment_link_url")
IMAGE_DIR = Path("images")
DEFAULT_IMAGE_BASE_URL = "https://thomasguest.art/images"


# ---------- helpers ----------

def parse_price(text):
    """'7', '£7' or '£7.50' -> pence (int)."""
    s = str(text).strip().lstrip("£").replace(",", "")
    try:
        pence = Decimal(s) * 100
    except InvalidOperation:
        raise ValueError(f"Can't parse price {text!r}")
    if pence != pence.to_integral_value() or pence <= 0:
        raise ValueError(f"Bad price {text!r}")
    return int(pence)


def normalise_base(url):
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    return url.rstrip("/")


def resolve_image(p, base_url):
    """Return (local_path_or_None, public_url) for a product's image."""
    img = p.get("image") or p["slug"]
    if img.startswith(("http://", "https://")):
        return None, img
    if "/" not in img and "." not in img:  # bare name -> images/<name>-mobile.jpg
        img = f"{IMAGE_DIR.as_posix()}/{img}-mobile.jpg"
    local = Path(img)
    rel = local.as_posix()
    prefix = IMAGE_DIR.as_posix() + "/"
    if rel.startswith(prefix):
        rel = rel[len(prefix):]
    return local, f"{base_url}/{quote(rel)}"


def url_ok(url):
    try:
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status == 200
    except (urllib.error.URLError, ValueError):
        return False


def attr(obj, name, default=None):
    """Read a field from a Stripe object or plain dict.

    Newer stripe-python versions no longer make StripeObject a dict (no .get),
    and missing optional fields raise AttributeError.
    """
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    try:
        return getattr(obj, name)
    except AttributeError:
        return default


def link_state(link):
    """Return (completed_sessions_count, limit_or_None) for a payment link."""
    cs = attr(attr(link, "restrictions"), "completed_sessions")
    return attr(cs, "count", 0) or 0, attr(cs, "limit")


def label(p):
    return f"{p['slug']} / {p['name']}"


def expand(products, only_slugs):
    """Return a list of (working_dict, target_dict) pairs.

    Plain products: both are the same dict. Variants: working_dict is the parent
    merged with the variant; target_dict is the variant itself, which is where
    the Stripe IDs get written back so they end up in the output file.
    """
    work = []
    for parent in products:
        if only_slugs and parent["slug"] not in only_slugs:
            continue
        variants = parent.get("variants")
        if not variants:
            work.append((parent, parent))
            continue
        skip = {"variants", "available", *ID_KEYS}
        base = {k: v for k, v in parent.items() if k not in skip}
        for v in variants:
            if "label" not in v and "name" not in v:
                sys.exit(f"{parent['slug']}: every variant needs a 'label'")
            merged = {**base, **v}
            if "name" not in v:
                merged["name"] = f"{parent['name']} ({v['label']})"
            if "price" not in merged:
                sys.exit(f"{label(merged)}: missing price")
            work.append((merged, v))
    return work


# ---------- products ----------

def sync_product(p, image_url):
    if not p.get("product_ID"):
        kwargs = dict(
            name=p["name"],
            description=p["description"],
            shippable=True,
            tax_code=TAX_CODE,
            metadata={"slug": p["slug"]},
        )
        if image_url:
            kwargs["images"] = [image_url]
        product = stripe.Product.create(**kwargs)
        print(f"  + created product {product.id}")
    else:
        product = stripe.Product.retrieve(p["product_ID"])  # raises if not found
        changes = {}
        if product.name != p["name"]:
            changes["name"] = p["name"]
        if (attr(product, "description") or "") != p["description"]:
            changes["description"] = p["description"]
        if image_url and list(attr(product, "images") or []) != [image_url]:
            changes["images"] = [image_url]
        if not product.active:
            changes["active"] = True
        if changes:
            product = stripe.Product.modify(product.id, **changes)
            print(f"  ~ updated product ({', '.join(changes)})")

    p["product_ID"] = product.id
    return product


# ---------- prices ----------

def sync_price(product, pence, p):
    old = None
    old_id = p.get("price_ID") or attr(product, "default_price")
    if old_id:
        old = stripe.Price.retrieve(old_id)

    if (
        old
        and old.active
        and old.unit_amount == pence
        and old.currency == CURRENCY
        and old.product == product.id
    ):
        p["price_ID"] = old.id
        return old

    new = stripe.Price.create(
        product=product.id,
        unit_amount=pence,
        currency=CURRENCY,
        metadata={"slug": p["slug"]},
    )
    stripe.Product.modify(product.id, default_price=new.id)  # before archiving old
    if old and old.active:
        stripe.Price.modify(old.id, active=False)
        print(f"  ~ price changed: {old.unit_amount} -> {pence} pence "
              f"(new price {new.id}, old archived)")
    else:
        print(f"  + created price {new.id}")
    p["price_ID"] = new.id
    return new


# ---------- payment links ----------

def deactivate(link_id):
    stripe.PaymentLink.modify(link_id, active=False)


def has_consent(link):
    return attr(attr(link, "consent_collection"), "promotions") == "auto"


def sync_link(p, price, rates, sync_limits, consent):
    available = p.get("available")
    old = None
    if p.get("payment_link_ID"):
        old = stripe.PaymentLink.retrieve(p["payment_link_ID"])

    # Sold out: switch the link off and stop.
    if available is not None and available <= 0:
        if old and old.active:
            deactivate(old.id)
            print("  ~ sold out: payment link deactivated")
        else:
            print("  - sold out: no active link")
        return

    # Reuse existing link if it's active and points at the current price.
    if old and old.active:
        items = stripe.PaymentLink.list_line_items(old.id, limit=1)
        if items.data and items.data[0].price.id == price.id:
            if available is not None:
                count, limit = link_state(old)
                want = count + available
                if limit != want:
                    if sync_limits:
                        stripe.PaymentLink.modify(
                            old.id, restrictions={"completed_sessions": {"limit": want}}
                        )
                        print(f"  ~ payment limit {limit} -> {want}")
                    else:
                        print(f"  ! payment limit is {limit} but available={available} "
                              f"with {count} already sold (want {want}); "
                              f"use --sync-limits to apply")
            if consent and not has_consent(old):
                stripe.PaymentLink.modify(
                    old.id, consent_collection={"promotions": "auto"}
                )
                print("  ~ enabled promotional-email consent checkbox")
            p["payment_link_url"] = old.url
            return

    # Otherwise create a new link.
    max_qty = p.get("max_quantity", 1 if "edition" in p else DEFAULT_MAX_QTY)
    if available is not None:
        max_qty = min(max_qty, available)
    line_item = {"price": price.id, "quantity": 1}
    if max_qty > 1:
        line_item["adjustable_quantity"] = {
            "enabled": True, "minimum": 1, "maximum": max_qty,
        }

    kwargs = dict(
        line_items=[line_item],
        shipping_address_collection={"allowed_countries": COUNTRIES},
        shipping_options=[{"shipping_rate": r["ID"]} for r in rates],  # first = default
        metadata={"slug": p["slug"]},
    )
    if available is not None:
        kwargs["restrictions"] = {"completed_sessions": {"limit": available}}
    if consent:
        kwargs["consent_collection"] = {"promotions": "auto"}

    link = stripe.PaymentLink.create(**kwargs)
    print(f"  + created payment link {link.url}")
    if old and old.active:
        deactivate(old.id)
        print(f"  ~ old link {old.id} deactivated (its URL no longer works)")

    p["payment_link_ID"] = link.id
    p["payment_link_url"] = link.url


# ---------- main ----------

def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slugs", nargs="*",
                    help="only process entries with these slugs (default: all)")
    ap.add_argument("-i", "--input", default="products.json")
    ap.add_argument("-o", "--output", default="products.out.json")
    ap.add_argument("--image-base-url", default=DEFAULT_IMAGE_BASE_URL,
                    help="public URL of your images folder "
                         f"(default: {DEFAULT_IMAGE_BASE_URL})")
    ap.add_argument("--collect-consent", action="store_true",
                    help="show a promotional-email consent checkbox on payment links "
                         "(Stripe documents this as available to US merchants only)")
    ap.add_argument("--sync-limits", action="store_true",
                    help="update payment limits on existing links to match 'available'")
    ap.add_argument("--live", action="store_true",
                    help="required to use a live-mode key")
    args = ap.parse_args()

    key = os.environ.get("STRIPE_API_KEY", "")
    if not key:
        sys.exit("Set the STRIPE_API_KEY environment variable.")
    if key.startswith(("sk_live", "rk_live")) and not args.live:
        sys.exit("That's a LIVE key. Re-run with --live if you mean it.")
    stripe.api_key = key

    try:
        with open(args.input, encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        sys.exit(f"{args.input} isn't valid JSON: {e}")

    shipping = data["shipping"]
    products = data["products"]
    base_url = normalise_base(args.image_base_url)

    known_slugs = {p["slug"] for p in products}
    unknown = [s for s in args.slugs if s not in known_slugs]
    if unknown:
        sys.exit(f"Unknown slug(s): {', '.join(unknown)}")
    work = expand(products, args.slugs)
    selected = [p for p, _ in work]

    # Validate everything locally before touching Stripe.
    shipping_names = {s["name"] for s in shipping}
    images = {}
    for p in selected:
        parse_price(p["price"])
        local, url = resolve_image(p, base_url)
        if local is not None and not local.is_file():
            sys.exit(f"{label(p)}: missing image file {local}")
        images[id(p)] = url
        for name in p.get("shipping", []):
            if name not in shipping_names:
                sys.exit(f"{label(p)}: unknown shipping name {name!r}")

    for s in shipping:  # fail fast if a shipping rate ID is wrong
        stripe.ShippingRate.retrieve(s["ID"])

    failed = []
    try:
        for p, target in work:
            print(f"{label(p)}:")
            try:
                image_url = images[id(p)]
                if not url_ok(image_url):
                    print(f"  ! {image_url} not reachable yet; skipping image "
                          f"(re-run after deploying your site)")
                    image_url = None

                rates = [s for s in shipping
                         if "shipping" not in p or s["name"] in p["shipping"]]
                product = sync_product(p, image_url)
                price = sync_price(product, parse_price(p["price"]), p)
                sync_link(p, price, rates, args.sync_limits, args.collect_consent)
            except stripe.StripeError as e:
                print(f"  ERROR: {e}")
                if args.collect_consent:
                    print("  (If this mentions consent_collection, Stripe may not allow "
                          "promotional consent for your account; re-run without "
                          "--collect-consent.)")
                failed.append(label(p))
            finally:
                if target is not p:  # copy IDs back into the variant
                    for k in ID_KEYS:
                        if k in p:
                            target[k] = p[k]
    finally:
        # Always write what we have, even after a failure part-way through.
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
            f.write("\n")
        print(f"\nWrote {args.output}")

    if failed:
        sys.exit("Failed:\n  " + "\n  ".join(failed))


if __name__ == "__main__":
    main()
