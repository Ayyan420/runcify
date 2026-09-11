"""
Small shared helpers for ModelAdmin list_display columns that need to look
like a real, clickable action -- not a plain hyperlink. Django's own
`<a class="button">` convention isn't actually styled by django-unfold at
all (confirmed by grepping its compiled CSS: no `.button` rule exists),
so a raw `class="button"` link renders with zero button chrome. Reusing
Unfold's own `unfold/components/button.html` -- the exact template its
real "Save" button renders with -- guarantees the classes are genuinely
compiled into its stylesheet, since that's a template Unfold itself
renders on every change form.
"""

from django.template.loader import render_to_string
from django.utils.safestring import mark_safe


def admin_button(href: str, label: str, icon: str | None = None, variant: str | None = None) -> str:
    html = render_to_string(
        "unfold/components/button.html",
        {"href": href, "children": label, "icon": icon, "variant": variant},
    )
    return mark_safe(html)
