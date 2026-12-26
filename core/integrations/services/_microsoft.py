"""The Microsoft account the Outlook services share."""
from core.integrations.base import Account

GRAPH = "https://graph.microsoft.com/v1.0"

MICROSOFT = Account(
    id="microsoft", name="Microsoft", methods=("oauth", "device"),
    hosts=("graph.microsoft.com",),
    setup=("In Microsoft Entra ID register an app as a public client with the redirect http://localhost "
           "(allow public client flows for the code method), then enter its application (client) ID."),
    authorize_url="https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
    token_url="https://login.microsoftonline.com/common/oauth2/v2.0/token",
    device_url="https://login.microsoftonline.com/common/oauth2/v2.0/devicecode",
    redirect_host="localhost",
    base_scopes=("offline_access", "User.Read"),
)
