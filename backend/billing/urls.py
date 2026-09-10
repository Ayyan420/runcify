from django.urls import path

from billing.views import (
    InvoiceListView,
    PlanListView,
    SubscriptionAddOnView,
    SubscriptionChangePlanView,
    SubscriptionCheckoutView,
)

urlpatterns = [
    path("plans/", PlanListView.as_view(), name="plan-list"),
    path("invoices/", InvoiceListView.as_view(), name="invoice-list"),
    path("subscriptions/<uuid:subscription_id>/checkout/", SubscriptionCheckoutView.as_view(), name="subscription-checkout"),
    path("subscriptions/<uuid:subscription_id>/change-plan/", SubscriptionChangePlanView.as_view(), name="subscription-change-plan"),
    path("subscriptions/<uuid:subscription_id>/add-ons/", SubscriptionAddOnView.as_view(), name="subscription-add-ons"),
]
