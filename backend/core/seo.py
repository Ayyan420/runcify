"""robots.txt, sitemap.xml and llms.txt for the public site.

Served by the API host and routed to it by the proxy (see docker-compose.prod.yml), so the
absolute links come from FRONTEND_URL instead of being baked into the frontend build.
"""

from django.conf import settings
from django.http import HttpResponse

PUBLIC_PATHS = ["/", "/signup", "/login", "/help", "/terms", "/privacy"]


def _site() -> str:
    return settings.FRONTEND_URL.rstrip("/")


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
