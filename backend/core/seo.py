"""robots.txt, sitemap.xml and llms.txt for the public site.

Served by the API host and routed to it by the proxy (see docker-compose.prod.yml), so the
absolute links come from FRONTEND_URL instead of being baked into the frontend build.
"""

from django.conf import settings
from django.http import HttpResponse

PUBLIC_PATHS = ["/", "/signup", "/login", "/help", "/terms", "/privacy"]


def _site() -> str:
    return (settings.SITE_URL or settings.FRONTEND_URL).rstrip("/")


def robots_txt(request):
    body = "\n".join([
        "User-agent: *",
        "Allow: /",
        "Disallow: /dashboard",
        "Disallow: /projects",
        "Disallow: /settings",
        "Disallow: /support",
        "Disallow: /admin/",
        "Disallow: /api/",
        "",
        f"Sitemap: {_site()}/sitemap.xml",
        "",
    ])
    return HttpResponse(body, content_type="text/plain; charset=utf-8")


def sitemap_xml(request):
    from branding.models import PageSeo

    hidden = set(PageSeo.objects.filter(hide_from_search=True).values_list("path", flat=True))
    urls = "".join(f"<url><loc>{_site()}{p}</loc></url>" for p in PUBLIC_PATHS if p not in hidden)
    body = f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
    return HttpResponse(body, content_type="application/xml; charset=utf-8")


def llms_txt(request):
    """A plain summary for AI assistants, built from the operator's own branding text."""
    from branding.models import BrandConfig, FaqItem

    brand = BrandConfig.objects.first()
    name = brand.product_name if brand else "Runcify"
    lines = [f"# {name}", ""]
    summary = (brand.seo_description if brand and brand.seo_description else "") or "Deploy apps from a GitHub repository with production and staging environments, backups and monitoring."
    lines += [f"> {summary}", "", "## Pages", ""]
    lines += [f"- [{p.strip('/') or 'Home'}]({_site()}{p})" for p in PUBLIC_PATHS]
    faqs = list(FaqItem.objects.filter(is_active=True)[:10])
    if faqs:
        lines += ["", "## Frequently asked questions", ""]
        for f in faqs:
            lines += [f"### {f.question}", f.answer, ""]
    return HttpResponse("\n".join(lines) + "\n", content_type="text/plain; charset=utf-8")


def google_check(request, name):
    """The file Google Search Console looks for (Admin, Brand configuration)."""
    from django.http import Http404

    from branding.models import BrandConfig

    brand = BrandConfig.objects.first()
    if not brand or not brand.google_site_verification or name != brand.google_site_verification.strip():
        raise Http404
    return HttpResponse(f"google-site-verification: {name}", content_type="text/html; charset=utf-8")


def bing_check(request):
    from xml.sax.saxutils import escape

    from django.http import Http404

    from branding.models import BrandConfig

    brand = BrandConfig.objects.first()
    if not brand or not brand.bing_site_verification:
        raise Http404
    return HttpResponse(f'<?xml version="1.0"?>\n<users>\n\t<user>{escape(brand.bing_site_verification.strip())}</user>\n</users>', content_type="application/xml; charset=utf-8")


def _on_site(url: str) -> str:
    """Services that show a preview need the full address of a picture."""
    return url if not url or url.startswith(("https://", "http://")) else f"{_site()}/{url.lstrip('/')}"


def page_head(request):
    """Title, description and share picture of one page, as HTML.

    The web server of the site puts this in the <head> before it sends a page (frontend/nginx.conf). Services that
    show a preview of a shared link do not run JavaScript, so what BrandingContext.tsx sets in the browser never reaches them.
    """
    from django.utils.html import format_html, format_html_join

    from branding.models import BrandConfig, PageSeo

    path = "/" + request.headers.get("X-Page-Path", "/").split("?")[0].strip("/")
    brand = BrandConfig.objects.first()
    name = (brand.product_name if brand else "") or "Runcify"
    own = PageSeo.objects.filter(path=path).first()
    title = (own.title if own else "") or (brand.seo_title if brand else "") or f"{name} — Cloud Platform for Odoo, Node & Python"
    description = (
        (own.description if own else "") or (brand.seo_description if brand else "")
        or "Deploy apps from a GitHub repository with production and staging environments, backups and monitoring."
    )
    picture = ""
    if brand:
        picture = brand.seo_og_image.url if brand.seo_og_image else brand.logo.url if brand.logo else brand.logo_url
    large = not picture or bool(brand and brand.seo_og_image)
    if not picture and name == "Runcify":
        picture = "/share.png"  # carries the name Runcify, so a brand of your own never gets it
    picture = _on_site(picture)
    address = _site() + path

    tags = [("name", "title", title), ("name", "description", description)]
    if brand and brand.seo_keywords:
        tags.append(("name", "keywords", brand.seo_keywords))
    tags += [
        ("name", "author", name),
        ("name", "robots", "noindex, nofollow" if own and own.hide_from_search else "index, follow"),
        ("property", "og:type", "website"),
        ("property", "og:site_name", name),
        ("property", "og:title", title),
        ("property", "og:description", description),
        ("property", "og:url", address),
        ("name", "twitter:card", "summary_large_image" if picture and large else "summary"),
        ("name", "twitter:title", title),
        ("name", "twitter:description", description),
    ]
    if brand and brand.seo_twitter_handle:
        tags.append(("name", "twitter:site", "@" + brand.seo_twitter_handle.lstrip("@")))
    if picture:
        tags += [("property", "og:image", picture), ("name", "twitter:image", picture)]
    body = format_html(
        '<title id="page-title">{}</title>\n<link rel="canonical" id="canonical-url" href="{}" />\n{}\n',
        title, address, format_html_join("\n", '<meta {}="{}" content="{}" />', tags),
    )
    return HttpResponse(body, content_type="text/html; charset=utf-8")
