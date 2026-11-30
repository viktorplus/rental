"""Names of the role groups and of the moderator group; the groups themselves are created by data migrations."""

TENANT_GROUP = "tenant"
LANDLORD_GROUP = "landlord"
# The groups that are roles of the API, in the order a profile lists them; other groups are not shown to clients.
ROLE_GROUPS = (TENANT_GROUP, LANDLORD_GROUP)
# Staff who verify landlords in the admin; not a role of the API.
MODERATOR_GROUP = "moderator"

# The HttpOnly cookies with the JWT tokens: login and refresh set them, logout deletes them.
ACCESS_COOKIE = "access_token"
REFRESH_COOKIE = "refresh_token"
