from rest_framework.pagination import CursorPagination


class CreatedAtCursorPagination(CursorPagination):
    """
    docs/dev/04-api-reference.md: "Pagination: cursor-based, not offset."
    Every Runcify model uses `created_at` (core.models.TimestampedModel),
    so this is the one pagination class the whole API shares.
    """

    ordering = "-created_at"
    page_size = 20
