from django.urls import path

from billing.manual_views import (
    ManualMethodListView,
    ManualPaymentCancelView,
    ManualPaymentListCreateView,
    ManualQuoteView,
    ManualReceiptView,
)
from billing.views import (
    CustomInvoiceListView,
    CustomInvoicePayView,
    CustomInvoicePdfView,
    CustomReceiptPdfView,
    InvoiceListView,
    InvoicePdfView,
    ReceiptPdfView,
    PlanListView,
    SubscriptionAddOnView,
    SubscriptionChangePlanView,
    SubscriptionCheckoutView,
)

urlpatterns = [
    path("plans/", PlanListView.as_view(), name="plan-list"),
    path("manual/methods/", ManualMethodListView.as_view(), name="manual-methods"),
    path("manual/payments/", ManualPaymentListCreateView.as_view(), name="manual-payments"),
    path("manual/payments/<uuid:payment_id>/cancel/", ManualPaymentCancelView.as_view(), name="manual-payment-cancel"),
    path("manual/payments/<uuid:payment_id>/receipt/", ManualReceiptView.as_view(), name="manual-payment-receipt"),
    path("subscriptions/<uuid:subscription_id>/manual-quote/", ManualQuoteView.as_view(), name="manual-quote"),
    path("subscriptions/<uuid:subscription_id>/manual-payment/", ManualPaymentListCreateView.as_view(), name="manual-payment-submit"),
    path("invoices/", InvoiceListView.as_view(), name="invoice-list"),
    path("custom-invoices/", CustomInvoiceListView.as_view(), name="custom-invoice-list"),
    path("custom-invoices/<uuid:invoice_id>/pay/", CustomInvoicePayView.as_view(), name="custom-invoice-pay"),
    path("custom-invoices/<uuid:invoice_id>/pdf/", CustomInvoicePdfView.as_view(), name="custom-invoice-pdf"),
    path("custom-invoices/<uuid:invoice_id>/receipt/", CustomReceiptPdfView.as_view(), name="custom-receipt-pdf"),
    path("invoices/<uuid:invoice_id>/pdf/", InvoicePdfView.as_view(), name="invoice-pdf"),
    path("invoices/<uuid:invoice_id>/receipt/", ReceiptPdfView.as_view(), name="receipt-pdf"),
    path("subscriptions/<uuid:subscription_id>/checkout/", SubscriptionCheckoutView.as_view(), name="subscription-checkout"),
    path("subscriptions/<uuid:subscription_id>/change-plan/", SubscriptionChangePlanView.as_view(), name="subscription-change-plan"),
    path("subscriptions/<uuid:subscription_id>/add-ons/", SubscriptionAddOnView.as_view(), name="subscription-add-ons"),
]
