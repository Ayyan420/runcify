from billing.providers.stripe_provider import StripeProvider

_PROVIDERS = {
    "stripe": StripeProvider,
    # Add a second processor here later, e.g. "paypal": PayPalProvider --
    # see docs/dev/14-payment-providers.md.
}


def card_provider_slug(subscription) -> str:
    """Who takes this subscription's card payments. "manual" only says that the last period was paid by bank transfer."""
    return subscription.payment_provider if subscription.payment_provider in _PROVIDERS else "stripe"


def get_provider(slug: str):
    provider_cls = _PROVIDERS.get(slug)
    if not provider_cls:
        raise ValueError(f"Unknown payment provider: {slug}")
    return provider_cls()
