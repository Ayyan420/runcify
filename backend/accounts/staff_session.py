"""A staff member signed in as a customer can look around and fix things, but not do what only the customer may decide.

ImpersonationExchangeView marks the token; this class, used for every API call, refuses the calls below when the mark is there."""

import re

from rest_framework.exceptions import PermissionDenied
from rest_framework_simplejwt.authentication import JWTAuthentication

READ = {"GET", "HEAD", "OPTIONS"}
# Money, the account itself, deleting, and replacing production data.
REFUSED = re.compile(
    r"^/api/(billing/|accounts?/|auth/(?!logout)|workspaces/|projects/[^/]+/(delete-request|leave|members|invitations)|environments/backups/[^/]+/restore-to-production|environments/[^/]+/backups/import)"
)

TAKES_DATA = re.compile(r"^/api/environments/backups/[^/]+/download")  # the customer's whole database: the admin does not offer it to staff either


class Authentication(JWTAuthentication):
    def authenticate(self, request):
        found = super().authenticate(request)
        if found and found[1].get("by_staff") and (TAKES_DATA.match(request.path) or request.method not in READ and (request.method == "DELETE" or REFUSED.match(request.path))):
            raise PermissionDenied("You are signed in as this customer. Only they can pay, delete, change their account, download backups or replace production data.")
        return found
