"""Constants for the Paperless-ngx client."""

from typing import Final

# Newest API version the client supports. The client uses the newest
# version that both the client and the server support (see initialize()).
# Paperless-ngx 2.x supports up to 9, 3.x supports 9 and 10.
API_VERSION: Final = 10

# Oldest API version the client still works with. The endpoints the client
# uses are the same in versions 9 and 10.
MIN_API_VERSION: Final = 9

DEFAULT_TIMEOUT: Final = 10.0

HEADER_API_VERSION: Final = "X-Api-Version"
HEADER_SERVER_VERSION: Final = "X-Version"

# Messages Django REST framework uses for failed token authentication.
DETAIL_INVALID_TOKEN: Final = "Invalid token."
DETAIL_INACTIVE_USER: Final = "User inactive or deleted."
