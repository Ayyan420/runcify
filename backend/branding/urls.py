from django.urls import path

from branding.views import BrandingView, ContactMessageView, DatabaseCatalogView, StackCatalogView

urlpatterns = [
    path("", BrandingView.as_view(), name="branding"),
    path("stacks/", StackCatalogView.as_view(), name="stack-catalog"),
    path("databases/", DatabaseCatalogView.as_view(), name="database-catalog"),
    path("contact/", ContactMessageView.as_view(), name="contact-message"),
]
