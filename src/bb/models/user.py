from dataclasses import dataclass, field
from typing import Dict, List, Optional, Self


from bb.core.config import BBConfig
from bb.models.base import BaseModel, BitbucketClient
from bb.tui.types import RepositoryType
from bb.typeshed import Err, Ok, Result


@dataclass
class UserStatus:
    """Represents the authentication and account status of a user"""

    display_name: str
    nickname: str
    account_status: str
    has_2fa_enabled: bool
    credential_preview: str  # First 4 chars + asterisks
    scopes: List[str]
    uuid: str
    is_api_token: bool = False

    def format_message(self) -> List[str]:
        """Format the status as a list of message lines"""
        msg = ["[bold]bitbucket.org[/]"]
        msg.append(f"- Logged in as [bold]{self.display_name}[/] ({self.nickname})")
        msg.append(f"- Account status: {self.account_status}")
        msg.append(f"- 2FA enabled: {self.has_2fa_enabled}")
        if self.is_api_token:
            msg.append("- Auth method: API Token")
            msg.append(f"- Token: {self.credential_preview}")
        else:
            msg.append("- Auth method: App Password [yellow](deprecated)[/]")
            msg.append(f"- App password: {self.credential_preview}")
        msg.append(f"- Scopes: {[f"'{s}'" for s in self.scopes]}")
        return msg


@dataclass
class User(BaseModel):
    """Represents a Bitbucket user with their key attributes"""

    INCLUDED_FIELDS = [
        "uuid",
        "nickname",
        "display_name",
        "account_status",
        "has_2fa_enabled",
        "is_staff",
    ]

    EXCLUDED_FIELDS = [
        "links",
        "created_on",
    ]

    uuid: str
    display_name: str
    nickname: Optional[str] = None
    account_status: Optional[str] = None
    has_2fa_enabled: Optional[bool] = None
    is_staff: Optional[bool] = False
    type: str = "user"
    links: Dict = field(default_factory=dict)

    @classmethod
    def resource_path(cls) -> str:
        """Return the base resource path for user endpoints"""
        return "users"

    @classmethod
    def from_api_response(cls, data: Dict) -> "User":
        """Create a User instance from API response data"""
        return cls(
            uuid=data["uuid"],
            display_name=data["display_name"],
            nickname=data.get("nickname"),
            account_status=data.get("account_status"),
            has_2fa_enabled=data.get("has_2fa_enabled"),
            is_staff=data.get("is_staff", False),
            type=data.get("type", "user"),
            links=data.get("links", {}),
        )

    @classmethod
    def from_current_config(cls) -> Self:
        conf = BBConfig()
        # For API Token auth, username won't exist - fall back to email
        display_name = conf.get("auth.username") or conf.get("auth.email")
        return cls(uuid=conf.get("auth.uuid"), display_name=display_name)

    @classmethod
    def validate_credentials(
        cls, identifier: str, credential: str, is_api_token: bool = False
    ) -> Result[UserStatus, Exception]:
        """Validate credentials by making an authenticated request with them.

        Args:
            identifier: Username (for App Password) or email (for API Token)
            credential: The App Password or API Token
            is_api_token: True if credential is an API Token (starts with ATAT)
        """
        client = BitbucketClient(BBConfig())  # Create new client
        result = client._make_request(
            "GET", f"{cls.BASE_API_URL}/user", auth=(identifier, credential)
        )

        if result.is_err():
            return result

        # Get response data
        user_data = result.unwrap()

        # Create status object with provided credentials
        credential_preview = f"{credential[:4]}{'*' * max(0, len(credential) - 4)}"
        scopes = user_data["headers"]["X-Oauth-Scopes"].split(",")

        return Ok(
            UserStatus(
                display_name=user_data["display_name"],
                nickname=user_data.get(
                    "nickname", user_data.get("username", "unknown")
                ),
                account_status=user_data.get("account_status", "unknown"),
                has_2fa_enabled=user_data.get("has_2fa_enabled", False),
                credential_preview=credential_preview,
                scopes=scopes,
                uuid=user_data.get("uuid", ""),
                is_api_token=is_api_token,
            )
        )

    @classmethod
    def get_status(cls) -> Result[UserStatus, Exception]:
        """Get the current user's authentication and account status"""
        client = cls.client()
        raw_result = client.get(f"{cls.BASE_API_URL}/user")
        if raw_result.is_err():
            return raw_result

        raw_response = raw_result.unwrap()
        user_data = raw_response

        # Get credential from config - API Token takes precedence
        conf = BBConfig()
        token = conf.get("auth.token")
        if token:
            credential = token
            is_api_token = True
        else:
            credential = conf.get("auth.app_password")
            is_api_token = False

        if not credential:
            return Err(Exception("No credentials configured"))

        credential_preview = f"{credential[:4]}{'*' * max(0, len(credential) - 4)}"

        # Extract scopes from response headers
        scopes = raw_response["headers"]["X-Oauth-Scopes"].split(",")

        return Ok(
            UserStatus(
                display_name=user_data["display_name"],
                nickname=user_data.get(
                    "nickname", user_data.get("username", "unknown")
                ),
                account_status=user_data.get("account_status", "unknown"),
                has_2fa_enabled=user_data.get("has_2fa_enabled", False),
                credential_preview=credential_preview,
                scopes=scopes,
                uuid=user_data.get("uuid", ""),
                is_api_token=is_api_token,
            )
        )

    @property
    def web_url(self) -> str:
        """Get the web URL for the user's profile"""
        if self.links and "html" in self.links:
            return self.links["html"]["href"]
        return f"{self.BASE_WEB_URL}/{self.nickname or self.uuid}"

    @property
    def api_detail_url(self) -> str:
        """Get the API URL for this specific user"""
        return f"{self.api_url()}/{self.uuid}"

    def get_repositories(self) -> Result[List[RepositoryType], Exception]:
        """Get repositories owned by this user"""
        from bb.models import Repository

        result = self.client().get(
            f"{self.api_url()}/{self.uuid}/repositories", model_cls=Repository
        )
        if result.is_err():
            return result

        data = result.unwrap()
        return Ok([Repository.from_api_response(repo) for repo in data["values"]])

    def __str__(self) -> str:
        return f"{self.display_name} ({self.nickname or self.uuid})"

    def __hash__(self):
        return hash(self.uuid)
