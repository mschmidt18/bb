import os
from pathlib import Path

import click
from requests.exceptions import HTTPError
from rich import print

from bb.core.config import BBConfig
from bb.models import User

# TODO - Make this configurable
CONF_DIR = Path(os.path.expanduser("~/.config/bb/"))
CONF_PATH = Path(os.path.expanduser("~/.config/bb/config.toml"))


@click.group()
def auth():
    """Authentication sub commands --help for more information"""
    pass


@auth.command()
@click.option(
    "--token",
    "-t",
    help="API Token (recommended, starts with ATAT) or App Password",
)
@click.option(
    "--app-password",
    help="[DEPRECATED] App password - use --token instead",
    hidden=True,
)
@click.option("--username", "-u", help="Bitbucket username (for App Password auth)")
@click.option(
    "--email", "-e", help="Atlassian account email (for API Token auth)"
)
def login(token, app_password, username, email):
    """Authenticate with Bitbucket Cloud.

    Supports both API Tokens (recommended) and App Passwords (legacy).

    \b
    For API Tokens (starting with 'ATAT'):
      - Use your Atlassian account email
      - Create at: https://id.atlassian.com/manage-profile/security/api-tokens

    \b
    For App Passwords (legacy, deprecated June 2026):
      - Use your Bitbucket username
      - Create at: https://bitbucket.org/account/settings/app-passwords/
    """
    # Handle --app-password for backward compatibility
    credential = token or app_password

    if not credential:
        credential = click.prompt(
            "API Token (recommended) or App Password", hide_input=True
        )

    # Auto-detect auth type based on ATAT prefix
    is_api_token = credential.startswith("ATAT")

    if is_api_token:
        # API Token flow - need email
        if not email:
            email = click.prompt("Atlassian account email")

        if username:
            print(
                "[yellow]Note: --username is ignored for API Token auth. "
                "Using --email instead.[/]"
            )

        try:
            result = User.validate_credentials(email, credential, is_api_token=True)
            status = result.unwrap()

            # Save validated credentials
            conf = BBConfig()
            conf.update("auth.email", email)
            conf.update("auth.token", credential)
            conf.update("auth.account_status", status.account_status)
            conf.update("auth.uuid", status.uuid)
            # Remove old app password config if present
            if conf.get("auth.app_password"):
                conf.delete("auth.app_password")
            if conf.get("auth.username"):
                conf.delete("auth.username")
            conf.write()

            print(
                f":key: Successfully authenticated with API Token as "
                f"[bold]{status.display_name}[/]"
            )

        except HTTPError as e:
            if e.response.status_code == 401:
                print(
                    ":x: [bold]401 - [red]Failed to authenticate, "
                    "double check your API token and email"
                )
            else:
                print(":x: [bold]Something went wrong")

    else:
        # App Password flow (legacy)
        if not username:
            username = click.prompt("Bitbucket username")

        # Show deprecation warning
        print(
            "[yellow]Warning: App Passwords are deprecated by Atlassian "
            "and will stop working June 2026.[/]"
        )
        print(
            "[yellow]Consider migrating to API Tokens: "
            "https://id.atlassian.com/manage-profile/security/api-tokens[/]"
        )

        try:
            result = User.validate_credentials(username, credential, is_api_token=False)
            status = result.unwrap()

            # Save validated credentials
            conf = BBConfig()
            conf.update("auth.username", username)
            conf.update("auth.app_password", credential)
            conf.update("auth.account_status", status.account_status)
            conf.update("auth.uuid", status.uuid)
            # Remove API token config if present
            if conf.get("auth.token"):
                conf.delete("auth.token")
            if conf.get("auth.email"):
                conf.delete("auth.email")
            conf.write()

            print(
                f":beaming_face_with_smiling_eyes: Successfully logged in as "
                f"[bold]{status.display_name}[/]"
            )

        except HTTPError as e:
            if e.response.status_code == 401:
                print(
                    ":x: [bold]401 - [red]Failed to authenticate, "
                    "double check your app password and username"
                )
            else:
                print(":x: [bold]Something went wrong")


@auth.command()
def status():
    """Show current authentication status"""
    conf = BBConfig()
    # Check for either API Token or App Password
    has_token = bool(conf.get("auth.token"))
    has_app_password = bool(conf.get("auth.app_password"))

    if not has_token and not has_app_password:
        print(":x: [bold]Not logged in")
        return

    try:
        result = User.get_status()
        if result.is_err():
            raise result.unwrap_err()

        user_status = result.unwrap()
        print("\n".join(user_status.format_message()))

    except HTTPError as e:
        if e.response.status_code == 401:
            if has_token:
                print(
                    ":x: [bold]401 - Failed to authenticate, "
                    "double check your API token and email"
                )
            else:
                print(
                    ":x: [bold]401 - Failed to authenticate, "
                    "double check your app password and username"
                )
        else:
            print(e)
            print(":x: [bold]Something went wrong")


@auth.command()
def logout():
    # Remove saved app password
    conf = BBConfig()
    conf.delete("auth")
    conf.write()
    print("[bold]Successfully removed saved credentials")
