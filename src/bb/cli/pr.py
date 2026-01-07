import json as json_lib
import re
import sys
from pathlib import Path

import click
from rich.console import Console
from rich.table import Table
from rich.text import Text

from bb.core.git import (
    edit_tmp_file,
    get_branch,
    get_current_branch,
    get_current_diff_to_main,
    get_default_branch,
    push_branch,
)
from bb.exceptions import GitPushRejectedException, IPWhitelistException
from bb.models import Repository, User
from bb.utils import repo_context_command
from bb.live_table import SelectableRow, generate_live_table


# UUID format validation regex (Bitbucket uses {uuid} format with braces)
UUID_PATTERN = re.compile(r"^\{?[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\}?$", re.IGNORECASE)


def validate_uuid(ctx, param, value):
    """Validate that each reviewer UUID is in valid format."""
    if not value:
        return value
    validated = []
    for uuid in value:
        if not UUID_PATTERN.match(uuid):
            raise click.BadParameter(f"Invalid UUID format: {uuid}")
        # Ensure UUID has braces (Bitbucket format)
        if not uuid.startswith("{"):
            uuid = "{" + uuid + "}"
        validated.append(uuid)
    return tuple(validated)


def validate_description_file(ctx, param, value):
    """Validate that description file exists and is readable, or handle stdin."""
    if value is None:
        return None
    if value == "-":
        # Read from stdin
        return sys.stdin.read()
    path = Path(value)
    if not path.exists():
        raise click.BadParameter(f"File not found: {value}")
    if not path.is_file():
        raise click.BadParameter(f"Not a file: {value}")
    try:
        return path.read_text()
    except Exception as e:
        raise click.BadParameter(f"Cannot read file: {e}")

console = Console()


@click.group()
def pr():
    pass


@pr.command()
@click.option(
    "--all",
    "-a",
    "_all",
    is_flag=True,
    help="Show all open pullrequests",
    default=False,
)
@click.option(
    "--mine",
    "-m",
    is_flag=True,
    help="Show only my open pullrequests",
    default=False,
)
@click.option(
    "--reviewing",
    "-r",
    is_flag=True,
    help="Show only pullrequests I'm reviewing",
    default=False,
)
@repo_context_command
def list(repo_slug, _all, mine, reviewing):
    """Fetch open pullrequests from current repository"""
    workspace, slug = repo_slug.split("/")
    repo = Repository(workspace=workspace, slug=slug)

    with Console().status("Fetching pull requests..."):
        try:
            result = repo.pullrequests.list(_all=_all, reviewing=reviewing, mine=mine)
            prs = result.unwrap()
        except Exception as e:
            print(f"{e}")
            return

    if _all:
        title = "All open pullrequests"
    elif reviewing:
        title = "Open pullrequests I'm reviewing"
    elif mine:
        title = "My open pullrequests"
    else:
        title = f"PR {_all}{reviewing}{mine}"

    table = Table(title=title)
    table.add_column("Id", justify="left", style="cyan")
    table.add_column("author", style="magenta")
    table.add_column("Title")
    table.add_column("Approvals", style="green", justify="right", no_wrap=True)

    for pr in prs:
        table.add_row(
            f"[link={pr.web_url}]{pr.id}[/link]",
            pr.author,
            pr.title,
            ",".join(pr.approvals),
        )
    console.print(table)


@pr.command()
@click.option(
    "--src", "-s", help="Source branch for pull request (default [current branch])"
)
@click.option(
    "--dest",
    "-d",
    help="Destination branch for pull request (default [current branch])",
)
@click.option(
    "--close-source-branch",
    "-c",
    is_flag=True,
    default=True,
    help="Close source branch after merge [bool]",
)
@click.option(
    "--title",
    "-t",
    help="Pull request title (bypasses editor when used with --description or --description-file)",
)
@click.option(
    "--description",
    "-D",
    "description_text",
    help="Pull request description (bypasses editor when used with --title)",
)
@click.option(
    "--description-file",
    callback=validate_description_file,
    help="Read description from file (use '-' for stdin)",
)
@click.option(
    "--reviewer",
    "-r",
    multiple=True,
    callback=validate_uuid,
    help="Reviewer UUID (can be specified multiple times)",
)
@click.option(
    "--default-reviewers",
    is_flag=True,
    default=False,
    help="Auto-select effective/default reviewers without prompting",
)
@click.option(
    "--no-reviewers",
    is_flag=True,
    default=False,
    help="Create PR without any reviewers",
)
@click.option(
    "--yes",
    "-y",
    is_flag=True,
    default=False,
    help="Non-interactive mode (requires --title)",
)
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    default=False,
    help="Output created PR details as JSON",
)
@click.option(
    "--no-push",
    is_flag=True,
    default=False,
    help="Skip pushing the branch before creating PR",
)
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Validate and show what would be created without actually creating the PR",
)
@repo_context_command
def create(
    repo_slug,
    close_source_branch,
    src,
    dest,
    title,
    description_text,
    description_file,
    reviewer,
    default_reviewers,
    no_reviewers,
    yes,
    as_json,
    no_push,
    dry_run,
):
    """Create a new pull request.
    
    For non-interactive/automated workflows, use --title with --description or
    --description-file, and one of --reviewer, --default-reviewers, or --no-reviewers.
    """
    workspace, slug = repo_slug.split("/")
    repo = Repository(workspace=workspace, slug=slug)

    # Validate mutually exclusive reviewer options
    reviewer_options = sum([bool(reviewer), default_reviewers, no_reviewers])
    if reviewer_options > 1:
        console.print("[bold red]Error:[/] --reviewer, --default-reviewers, and --no-reviewers are mutually exclusive")
        return

    # Validate --yes requirements
    if yes and not title:
        console.print("[bold red]Error:[/] --yes requires --title to be specified")
        return

    # Validate description options
    if description_text and description_file:
        console.print("[bold red]Error:[/] --description and --description-file are mutually exclusive")
        return

    # Determine effective description
    description = description_file or description_text

    # In non-interactive mode, require description when title is provided
    if yes and title and not description:
        console.print("[bold red]Error:[/] --yes mode requires --description or --description-file when --title is specified")
        return

    # In non-interactive mode, require reviewer specification
    if yes and not (reviewer or default_reviewers or no_reviewers):
        console.print("[bold red]Error:[/] --yes mode requires --reviewer, --default-reviewers, or --no-reviewers")
        return

    if not src:
        src = get_current_branch().unwrap()
    else:
        try:
            src = get_branch(src).unwrap()
        except Exception:
            console.print(f"[bold red]Unable to find branch {src}")
            return

    dest = dest or get_default_branch().unwrap()

    if not as_json:
        console.print(
            f"Creating new pull request for [bold blue]{src}[/] into [bold blue]{dest}[/] for {repo_slug}"
        )
    if not get_current_diff_to_main().unwrap():
        if as_json:
            print(json_lib.dumps({"error": "No changes on local branch"}))
        else:
            console.print("[bold red]Aborting - no changes on local branch")
        return

    # Push branch unless --no-push is specified
    if not no_push:
        with Console().status("Pushing local branch"):
            try:
                push_branch(src).unwrap()
            except (GitPushRejectedException, IPWhitelistException) as e:
                if as_json:
                    print(json_lib.dumps({"error": f"Error pushing {src}: {e}"}))
                else:
                    console.print(f"[bold red]Error pushing {src}")
                    console.print(f"[bold red]{e}")
                return

    # Get title and description - either from CLI args or interactive editor
    if title and description is not None:
        # Both provided via CLI, skip editor
        pass
    else:
        # Need interactive editor
        if yes:
            console.print("[bold red]Error:[/] Interactive input required but --yes mode enabled")
            return
        
        with Console().status("Generating PR Description"):
            default_desc = repo.get_default_description(src, dest).unwrap()
            try:
                title, description = edit_tmp_file(
                    default_desc.format_for_editor()
                ).unwrap()
            except ValueError:
                console.print("[bold red]Aborting due to empty description")
                return

    # Handle reviewer selection
    selected_reviewers = []
    
    if no_reviewers:
        # No reviewers requested
        selected_reviewers = []
    elif reviewer:
        # Reviewers specified via CLI
        selected_reviewers = [User(display_name="", uuid=uuid) for uuid in reviewer]
    elif default_reviewers:
        # Auto-select effective reviewers (skip CODEOWNERS in non-interactive mode)
        with Console().status("Calculating effective reviewers"):
            effective_reviewers = repo.get_effective_reviewers(src, dest, include_codeowners=False).unwrap()
        selected_reviewers = [er for er in effective_reviewers if er.uuid != User.from_current_config().uuid]
    else:
        # Interactive reviewer selection
        if yes:
            console.print("[bold red]Error:[/] Interactive input required but --yes mode enabled")
            return
        
        # Fetch 'effective_reviewers' which should be the total set of default reviewers
        # and CODEOWNERS defined reviewers - pre-selected, and some number of recommended reviewers - un-selected.
        # Generate a list of `live_table` rows that have all of these users pre-selected
        with Console().status("Calculating effective reviewers"):
            effective_reviewers = repo.get_effective_reviewers(src, dest).unwrap()

        with Console().status("Fetching recommended reviewers"):
            recommended_reviewers = repo.get_recommended_reviewers(src, dest).unwrap()

        rows = []

        for rev in recommended_reviewers:
            # Look ahead into effective reviewers, if the user is already in there, dont add them
            if (
                rev not in effective_reviewers
                and rev.uuid != User.from_current_config().uuid
            ):
                name = Text(rev.display_name)
                name.apply_meta({"uuid": rev.uuid})
                rows.append(SelectableRow([name], selected=False))

        # Effective reviewers should be added by default
        for er in effective_reviewers:
            if er.uuid != User.from_current_config().uuid:
                name = Text(er.display_name, style="bold magenta")
                name.apply_meta({"uuid": er.uuid})
                rows.append(SelectableRow([name], selected=True))

        selected_reviewers = [
            User(display_name=u[0].plain, uuid=u[0].spans[0].style.meta["uuid"])
            for u in generate_live_table(
                "\n\n[bold]Select Reviewers[/bold]\n(space to select, enter to submit)",
                ["name"],
                rows,
            )
        ]

    # Dry run - show what would be created
    if dry_run:
        pr_info = {
            "title": title,
            "description": description,
            "source_branch": src,
            "dest_branch": dest,
            "close_source_branch": close_source_branch,
            "reviewers": [{"uuid": r.uuid, "display_name": r.display_name} for r in selected_reviewers],
        }
        if as_json:
            print(json_lib.dumps({"dry_run": True, "would_create": pr_info}, indent=2))
        else:
            console.print("\n[bold yellow]DRY RUN[/] - Would create PR with:")
            console.print(f"  [dim]Title:[/] {title}")
            console.print(f"  [dim]Source:[/] {src}")
            console.print(f"  [dim]Destination:[/] {dest}")
            console.print(f"  [dim]Close source branch:[/] {close_source_branch}")
            console.print(f"  [dim]Reviewers:[/] {len(selected_reviewers)}")
            for r in selected_reviewers:
                console.print(f"    - {r.display_name or r.uuid}")
            console.print(f"  [dim]Description:[/]\n{description}")
        return

    try:
        with Console().status("Creating pull request"):
            result = repo.pullrequests.create(
                title=title,
                source_branch=src,
                dest_branch=dest,
                description=description,
                reviewers=selected_reviewers,
            )
            pr = result.unwrap()
            if as_json:
                print(json_lib.dumps(pr.to_dict(), indent=2))
            else:
                console.print(f"Successfully created PR - {pr.web_url}")
    except Exception as exc:
        if as_json:
            print(json_lib.dumps({"error": str(exc)}))
        else:
            console.print(f"[bold red]Aborting: {str(exc)}")


@pr.command()
@repo_context_command
def review(repo_slug):
    """Interactive TUI for reviewing pull requests"""
    from bb.tui import review_prs

    review_prs(repo_slug)


@pr.command()
@click.argument("pr_id", type=int)
@click.option("--json", "as_json", is_flag=True, help="Output as JSON")
@repo_context_command
def view(repo_slug, pr_id, as_json):
    """View pull request details"""
    workspace, slug = repo_slug.split("/")
    repo = Repository(workspace=workspace, slug=slug)

    try:
        pr = repo.pullrequests.get(pr_id).unwrap()
    except Exception as e:
        console.print(f"[bold red]Error:[/] {e}")
        return

    if as_json:
        print(json_lib.dumps(pr.to_dict(), indent=2))
    else:
        console.print(f"[bold cyan]PR #{pr.id}[/] {pr.title}")
        console.print(f"[dim]Author:[/] {pr.author}")
        console.print(f"[dim]Branch:[/] {pr.branch}")
        console.print(f"[dim]Status:[/] {pr.status}")
        console.print(f"[dim]Reviewers:[/] {', '.join(pr.reviewers) or 'None'}")
        console.print(f"[dim]Approvals:[/] {', '.join(pr.approvals) or 'None'}")
        console.print(f"[dim]Comments:[/] {pr.comment_count}")
        console.print(f"[dim]URL:[/] {pr.web_url}")
        if pr.description:
            console.print(f"\n[bold]Description:[/]\n{pr.description}")


@pr.command()
@click.argument("pr_id", type=int)
@repo_context_command
def diff(repo_slug, pr_id):
    """Output pull request diff to stdout"""
    workspace, slug = repo_slug.split("/")
    repo = Repository(workspace=workspace, slug=slug)

    try:
        pr = repo.pullrequests.get(pr_id).unwrap()
        raw_diff = pr.get_raw_diff().unwrap()
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return

    print(raw_diff)


@pr.command()
@click.argument("pr_id", type=int)
@repo_context_command
def approve(repo_slug, pr_id):
    """Approve a pull request"""
    workspace, slug = repo_slug.split("/")
    repo = Repository(workspace=workspace, slug=slug)

    try:
        pr = repo.pullrequests.get(pr_id).unwrap()
        pr.approve().unwrap()
        console.print(f"[green]Successfully approved PR #{pr_id}[/]")
    except Exception as e:
        console.print(f"[bold red]Error:[/] {e}")


@pr.command()
@click.argument("pr_id", type=int)
@click.option("--body", "-b", required=True, help="Comment body text")
@repo_context_command
def comment(repo_slug, pr_id, body):
    """Add a comment to a pull request"""
    workspace, slug = repo_slug.split("/")
    repo = Repository(workspace=workspace, slug=slug)

    try:
        pr = repo.pullrequests.get(pr_id).unwrap()
        pr.add_comment(body).unwrap()
        console.print(f"[green]Comment added to PR #{pr_id}[/]")
    except Exception as e:
        console.print(f"[bold red]Error:[/] {e}")


@pr.command("request-changes")
@click.argument("pr_id", type=int)
@click.option("--body", "-b", required=True, help="Feedback explaining requested changes")
@repo_context_command
def request_changes(repo_slug, pr_id, body):
    """Request changes on a pull request"""
    workspace, slug = repo_slug.split("/")
    repo = Repository(workspace=workspace, slug=slug)

    try:
        pr = repo.pullrequests.get(pr_id).unwrap()
        pr.request_changes(body).unwrap()
        console.print(f"[yellow]Changes requested on PR #{pr_id}[/]")
    except Exception as e:
        console.print(f"[bold red]Error:[/] {e}")
