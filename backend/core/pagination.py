from rest_framework.pagination import CursorPagination


class CreatedAtCursorPagination(CursorPagination):
    """
    docs/dev/04-api-reference.md: "Pagination: cursor-based, not offset."
    Every Runcify model uses `created_at` (core.models.TimestampedModel),
    so this is the one pagination class the whole API shares.
    """

    ordering = "-created_at"
    page_size = 20


class LargeListPagination(CreatedAtCursorPagination):
    """For lists a screen needs in full (a project's environments: production, staging and every development branch)."""

    page_size = 500
    page_size_query_param = "page_size"
    max_page_size = 500
