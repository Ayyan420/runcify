from billing.providers.stripe_provider import StripeProvider

_PROVIDERS = {
    "stripe": StripeProvider,
    # Add a second processor here later, e.g. "paypal": PayPalProvider --
    # see docs/dev/14-payment-providers.md.
}


def get_provider(slug: str):
    provider_cls = _PROVIDERS.get(slug)
    if not provider_cls:
        raise ValueError(f"Unknown payment provider: {slug}")
    return provider_cls()
