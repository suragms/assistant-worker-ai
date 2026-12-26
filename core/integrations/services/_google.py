"""The Google account the Google services share."""
from core.integrations.base import Account

SCOPE = "https://www.googleapis.com/auth/"

GOOGLE = Account(
    id="google", name="Google", methods=("oauth",),
    hosts=("www.googleapis.com", "gmail.googleapis.com"),
    setup=("In Google Cloud Console make an OAuth client of type “Desktop app” with the Gmail, Calendar and "
           "Drive APIs enabled, then enter its client ID and client secret."),
    authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
    token_url="https://oauth2.googleapis.com/token",
    revoke_url="https://oauth2.googleapis.com/revoke",
    auth_extra=(("access_type", "offline"), ("prompt", "consent")),
    needs_secret=True,
)
