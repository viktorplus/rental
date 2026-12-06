"""Names of the role groups and of the moderator group; the groups themselves are created by data migrations."""

from django.utils.translation import gettext_lazy as _

TENANT_GROUP = "tenant"
LANDLORD_GROUP = "landlord"
# The permission that makes a person a landlord: the group gives it, and so may the admin to one person.
LANDLORD_PERMISSION = "listings.add_listing"
# The permission that makes a person a tenant: may book, and may become a landlord too.
TENANT_PERMISSION = "bookings.add_booking"
# The groups that are roles of the API, in the order a profile lists them; other groups are not shown to clients.
ROLE_GROUPS = (TENANT_GROUP, LANDLORD_GROUP)
# Staff who verify landlords in the admin; not a role of the API.
MODERATOR_GROUP = "moderator"

# What a link of a mail does: each purpose signs its tokens apart, so a token of one does not work for the other.
EMAIL_CONFIRMATION = "email-confirmation"
PASSWORD_RESET = "password-reset"
# How long a link of a mail works.
EMAIL_CONFIRMATION_HOURS = 12
PASSWORD_RESET_MINUTES = 30
# A queued mail refused this many times is not tried again: the address or the mail is wrong, not the mail server.
MAIL_ATTEMPTS = 10
# How many queued mails one run of send_mails tries at most.
SEND_MAILS_LIMIT = 100

# Errors of simplejwt that reach a client. The library has no catalog for "ru": marked here, they are translated in
# the catalogs of the project, and Django takes those first.
TOKEN_ERRORS = (
    _("No active account found with the given credentials"),
    _("No active account found for the given token."),
    _("Authorization header must contain two space-delimited values"),
    _("Given token not valid for any token type"),
    _("Token contained no recognizable user identification"),
    _("User not found"),
    _("User is inactive"),
    _("Token is expired"),
    _("Token is invalid"),
    _("Token is blacklisted"),
    _("Token has wrong type"),
)
