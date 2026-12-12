"""Constants for the Paperless-ngx integration."""

import logging

DOMAIN = "paperless_ngx"

LOGGER = logging.getLogger(__package__)

# Option with the ID of the custom field that holds the due dates of documents.
CONF_DUE_DATE_FIELD = "due_date_field"

ISSUE_DUE_DATE_FIELD_MISSING = "due_date_field_missing"
