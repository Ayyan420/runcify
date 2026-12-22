from rest_framework.throttling import ScopedRateThrottle


class WriteScopedThrottle(ScopedRateThrottle):
    """Like ScopedRateThrottle, but only POST/PUT/PATCH/DELETE count: reading a list never uses up the allowance.

    A view opts in with `write_throttle_scope = "<name>"` and `throttle_classes = [..., WriteScopedThrottle]`.
    """

    scope_attr = "write_throttle_scope"

    def allow_request(self, request, view):
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return True
        return super().allow_request(request, view)
