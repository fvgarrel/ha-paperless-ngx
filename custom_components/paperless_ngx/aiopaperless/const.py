"""Constants for the Paperless-ngx client."""

from typing import Final

# API version sent with every request. Paperless-ngx supports it since 3.0.
API_VERSION: Final = 10

DEFAULT_TIMEOUT: Final = 10.0

# Objects per page for list endpoints.
DEFAULT_PAGE_SIZE: Final = 100

HEADER_API_VERSION: Final = "X-Api-Version"
HEADER_SERVER_VERSION: Final = "X-Version"

# Messages Django REST framework uses for failed token authentication.
DETAIL_INVALID_TOKEN: Final = "Invalid token."
DETAIL_INACTIVE_USER: Final = "User inactive or deleted."
