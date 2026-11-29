"""The page class of all API lists: settings.REST_FRAMEWORK names it as the default."""

from rest_framework.pagination import PageNumberPagination


class DefaultPagination(PageNumberPagination):
    """Pages by number: ?page=2; the client may ask for another size with ?page_size=, but not above 50.

    The response is {"count", "next", "previous", "results"}; a page past the end is 404 not_found.
    """

    page_size = 20
    page_size_query_param = "page_size"
    # A larger page_size is cut to 50: one request cannot ask for the whole table.
    max_page_size = 50
