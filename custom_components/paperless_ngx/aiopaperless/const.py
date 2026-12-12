"""Constants for the Paperless-ngx client."""

from typing import Final

# API version sent with every request. Paperless-ngx keeps an older API
# version available for at least one year after a new one is released.
API_VERSION: Final = 10

# Oldest API version the client still works with.
MIN_API_VERSION: Final = 9

DEFAULT_TIMEOUT: Final = 10.0

HEADER_API_VERSION: Final = "X-Api-Version"
HEADER_SERVER_VERSION: Final = "X-Version"

# Messages Django REST framework uses for failed token authentication.
DETAIL_INVALID_TOKEN: Final = "Invalid token."
DETAIL_INACTIVE_USER: Final = "User inactive or deleted."
