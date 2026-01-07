"""Tests for PR CLI commands and model methods"""

import json
import tempfile
from unittest import mock

import pytest
from click.testing import CliRunner

from bb.cli.main import cli
from bb.cli.pr import validate_uuid, validate_description_file
from bb.models.pullrequest import PullRequest
from bb.typeshed import Ok, Err


@pytest.fixture
def mock_pr_data():
    """Standard mock PR API response data"""
    return {
        "id": 123,
        "title": "Test PR",
        "author": {"display_name": "Test User"},
        "description": "Test description",
        "state": "OPEN",
        "source": {
            "branch": {"name": "feature-branch"},
            "commit": {"hash": "abc123"},
            "repository": {"workspace": {"slug": "ws"}, "slug": "repo"},
        },
        "destination": {"commit": {"hash": "def456"}},
        "participants": [
            {"user": {"display_name": "Reviewer One"}, "role": "REVIEWER", "approved": True},
            {"user": {"display_name": "Reviewer Two"}, "role": "REVIEWER", "approved": False},
        ],
        "comment_count": 5,
        "created_on": "2024-01-15T10:30:00Z",
        "links": {"html": {"href": "https://bitbucket.org/ws/repo/pull-requests/123"}},
        "repository": {"workspace": {"slug": "ws"}, "slug": "repo"},
    }


@pytest.fixture
def mock_pr(mock_pr_data):
    """Create a PullRequest instance from mock data"""
    return PullRequest.from_api_response(mock_pr_data)


class TestPullRequestModel:
    """Tests for PullRequest model methods"""

    def test_to_dict(self, mock_pr):
        """Test to_dict returns correct dictionary structure"""
        result = mock_pr.to_dict()

        assert result["id"] == 123
        assert result["title"] == "Test PR"
        assert result["author"] == "Test User"
        assert result["description"] == "Test description"
        assert result["branch"] == "feature-branch"
        assert result["status"] == "Approved"
        assert result["comment_count"] == 5
        assert result["source_commit"] == "abc123"
        assert result["destination_commit"] == "def456"
        assert result["reviewers"] == ["Reviewer One", "Reviewer Two"]
        assert result["approvals"] == ["Reviewer One"]
        assert result["repository"]["workspace"] == "ws"
        assert result["repository"]["slug"] == "repo"
        assert "web_url" in result

    @mock.patch("bb.models.base.BitbucketClient._make_request")
    def test_get_raw_diff(self, mock_request, mock_pr):
        """Test get_raw_diff returns raw diff content"""
        expected_diff = "diff --git a/file.py b/file.py\n+added line"
        mock_request.return_value = Ok(expected_diff)

        result = mock_pr.get_raw_diff()

        assert result.is_ok()
        assert result.unwrap() == expected_diff

    @mock.patch("bb.models.base.BitbucketClient._make_request")
    def test_add_comment(self, mock_request, mock_pr):
        """Test add_comment posts to correct endpoint"""
        mock_request.return_value = Ok({"id": 456, "content": {"raw": "Test comment"}})

        result = mock_pr.add_comment("Test comment")

        assert result.is_ok()
        mock_request.assert_called_once()
        call_args = mock_request.call_args
        assert "comments" in call_args[0][1]
        assert call_args[1]["json"] == {"content": {"raw": "Test comment"}}

    @mock.patch("bb.models.base.BitbucketClient._make_request")
    def test_add_comment_error(self, mock_request, mock_pr):
        """Test add_comment handles API errors"""
        mock_request.return_value = Err(Exception("API Error"))

        result = mock_pr.add_comment("Test comment")

        assert result.is_err()

    @mock.patch("bb.models.base.BitbucketClient._make_request")
    def test_request_changes(self, mock_request, mock_pr):
        """Test request_changes posts comment and then request-changes"""
        mock_request.side_effect = [
            Ok({"id": 456, "content": {"raw": "Changes needed"}}),
            Ok({"status": "changes_requested"}),
        ]

        result = mock_pr.request_changes("Changes needed")

        assert result.is_ok()
        assert mock_request.call_count == 2

    @mock.patch("bb.models.base.BitbucketClient._make_request")
    def test_request_changes_comment_fails(self, mock_request, mock_pr):
        """Test request_changes returns error if comment fails"""
        mock_request.return_value = Err(Exception("Comment failed"))

        result = mock_pr.request_changes("Changes needed")

        assert result.is_err()
        assert mock_request.call_count == 1


class TestPRViewCommand:
    """Tests for bb pr view command"""

    @mock.patch("bb.utils.get_current_repo_slug")
    @mock.patch("bb.models.base.BitbucketClient._make_request")
    def test_view_success(self, mock_request, mock_repo_slug, mock_pr_data):
        """Test pr view displays PR details"""
        mock_repo_slug.return_value = Ok("ws/repo")
        mock_request.return_value = Ok(mock_pr_data)

        runner = CliRunner()
        result = runner.invoke(cli, ["pr", "view", "123"])

        assert result.exit_code == 0
        assert "Test PR" in result.output
        assert "Test User" in result.output
        assert "feature-branch" in result.output

    @mock.patch("bb.utils.get_current_repo_slug")
    @mock.patch("bb.models.base.BitbucketClient._make_request")
    def test_view_json_output(self, mock_request, mock_repo_slug, mock_pr_data):
        """Test pr view --json outputs valid JSON"""
        mock_repo_slug.return_value = Ok("ws/repo")
        mock_request.return_value = Ok(mock_pr_data)

        runner = CliRunner()
        result = runner.invoke(cli, ["pr", "view", "123", "--json"])

        assert result.exit_code == 0
        # Find the JSON part in the output (skip any log lines)
        output_lines = result.output.strip().split("\n")
        json_start = next(i for i, line in enumerate(output_lines) if line.startswith("{"))
        json_output = "\n".join(output_lines[json_start:])
        parsed = json.loads(json_output)
        assert parsed["id"] == 123
        assert parsed["title"] == "Test PR"

    @mock.patch("bb.utils.get_current_repo_slug")
    @mock.patch("bb.models.base.BitbucketClient._make_request")
    def test_view_pr_not_found(self, mock_request, mock_repo_slug):
        """Test pr view handles PR not found"""
        mock_repo_slug.return_value = Ok("ws/repo")
        mock_request.return_value = Err(Exception("PR not found"))

        runner = CliRunner()
        result = runner.invoke(cli, ["pr", "view", "999"])

        assert "Error:" in result.output


class TestPRDiffCommand:
    """Tests for bb pr diff command"""

    @mock.patch("bb.utils.get_current_repo_slug")
    @mock.patch("bb.models.base.BitbucketClient._make_request")
    def test_diff_success(self, mock_request, mock_repo_slug, mock_pr_data):
        """Test pr diff outputs diff content"""
        mock_repo_slug.return_value = Ok("ws/repo")
        diff_content = "diff --git a/file.py b/file.py\n+added line\n-removed line"
        mock_request.side_effect = [Ok(mock_pr_data), Ok(diff_content)]

        runner = CliRunner()
        result = runner.invoke(cli, ["pr", "diff", "123"])

        assert result.exit_code == 0
        assert "diff --git" in result.output
        assert "+added line" in result.output

    @mock.patch("bb.utils.get_current_repo_slug")
    @mock.patch("bb.models.base.BitbucketClient._make_request")
    def test_diff_error(self, mock_request, mock_repo_slug, mock_pr_data):
        """Test pr diff handles errors"""
        mock_repo_slug.return_value = Ok("ws/repo")
        mock_request.side_effect = [Ok(mock_pr_data), Err(Exception("Failed to get diff"))]

        runner = CliRunner()
        result = runner.invoke(cli, ["pr", "diff", "123"])

        assert "Error:" in result.output


class TestPRApproveCommand:
    """Tests for bb pr approve command"""

    @mock.patch("bb.utils.get_current_repo_slug")
    @mock.patch("bb.models.base.BitbucketClient._make_request")
    def test_approve_success(self, mock_request, mock_repo_slug, mock_pr_data):
        """Test pr approve succeeds"""
        mock_repo_slug.return_value = Ok("ws/repo")
        mock_request.side_effect = [Ok(mock_pr_data), Ok({"approved": True})]

        runner = CliRunner()
        result = runner.invoke(cli, ["pr", "approve", "123"])

        assert result.exit_code == 0
        assert "Successfully approved PR #123" in result.output

    @mock.patch("bb.utils.get_current_repo_slug")
    @mock.patch("bb.models.base.BitbucketClient._make_request")
    def test_approve_failure(self, mock_request, mock_repo_slug, mock_pr_data):
        """Test pr approve handles failure (e.g., can't approve own PR)"""
        mock_repo_slug.return_value = Ok("ws/repo")
        mock_request.side_effect = [Ok(mock_pr_data), Err(Exception("Cannot approve your own PR"))]

        runner = CliRunner()
        result = runner.invoke(cli, ["pr", "approve", "123"])

        assert "Error:" in result.output


class TestPRCommentCommand:
    """Tests for bb pr comment command"""

    @mock.patch("bb.utils.get_current_repo_slug")
    @mock.patch("bb.models.base.BitbucketClient._make_request")
    def test_comment_success(self, mock_request, mock_repo_slug, mock_pr_data):
        """Test pr comment adds comment successfully"""
        mock_repo_slug.return_value = Ok("ws/repo")
        mock_request.side_effect = [Ok(mock_pr_data), Ok({"id": 456})]

        runner = CliRunner()
        result = runner.invoke(cli, ["pr", "comment", "123", "--body", "Great work!"])

        assert result.exit_code == 0
        assert "Comment added to PR #123" in result.output

    def test_comment_missing_body(self):
        """Test pr comment requires --body option"""
        runner = CliRunner()
        result = runner.invoke(cli, ["pr", "comment", "123"])

        assert result.exit_code != 0
        assert "Missing option" in result.output or "required" in result.output.lower()

    @mock.patch("bb.utils.get_current_repo_slug")
    @mock.patch("bb.models.base.BitbucketClient._make_request")
    def test_comment_short_option(self, mock_request, mock_repo_slug, mock_pr_data):
        """Test pr comment works with -b short option"""
        mock_repo_slug.return_value = Ok("ws/repo")
        mock_request.side_effect = [Ok(mock_pr_data), Ok({"id": 456})]

        runner = CliRunner()
        result = runner.invoke(cli, ["pr", "comment", "123", "-b", "LGTM"])

        assert result.exit_code == 0
        assert "Comment added to PR #123" in result.output


class TestPRRequestChangesCommand:
    """Tests for bb pr request-changes command"""

    @mock.patch("bb.utils.get_current_repo_slug")
    @mock.patch("bb.models.base.BitbucketClient._make_request")
    def test_request_changes_success(self, mock_request, mock_repo_slug, mock_pr_data):
        """Test pr request-changes succeeds"""
        mock_repo_slug.return_value = Ok("ws/repo")
        mock_request.side_effect = [
            Ok(mock_pr_data),
            Ok({"id": 456}),  # comment
            Ok({"status": "changes_requested"}),  # request-changes
        ]

        runner = CliRunner()
        result = runner.invoke(cli, ["pr", "request-changes", "123", "--body", "Please fix the tests"])

        assert result.exit_code == 0
        assert "Changes requested on PR #123" in result.output

    @mock.patch("bb.utils.get_current_repo_slug")
    @mock.patch("bb.models.base.BitbucketClient._make_request")
    def test_request_changes_api_failure(self, mock_request, mock_repo_slug, mock_pr_data):
        """Test pr request-changes handles API failure"""
        mock_repo_slug.return_value = Ok("ws/repo")
        mock_request.side_effect = [
            Ok(mock_pr_data),
            Ok({"id": 456}),  # comment succeeds
            Err(Exception("Endpoint not supported")),  # request-changes fails
        ]

        runner = CliRunner()
        result = runner.invoke(cli, ["pr", "request-changes", "123", "-b", "Needs work"])

        assert "Error:" in result.output

    def test_request_changes_missing_body(self):
        """Test pr request-changes requires --body option"""
        runner = CliRunner()
        result = runner.invoke(cli, ["pr", "request-changes", "123"])

        assert result.exit_code != 0
        assert "Missing option" in result.output or "required" in result.output.lower()


class TestValidateUUID:
    """Tests for UUID validation callback"""

    def test_valid_uuid_with_braces(self):
        """Test valid UUID with braces is accepted"""
        result = validate_uuid(None, None, ("{12345678-1234-1234-1234-123456789abc}",))
        assert result == ("{12345678-1234-1234-1234-123456789abc}",)

    def test_valid_uuid_without_braces(self):
        """Test valid UUID without braces gets braces added"""
        result = validate_uuid(None, None, ("12345678-1234-1234-1234-123456789abc",))
        assert result == ("{12345678-1234-1234-1234-123456789abc}",)

    def test_invalid_uuid_raises_error(self):
        """Test invalid UUID raises BadParameter"""
        import click
        with pytest.raises(click.BadParameter):
            validate_uuid(None, None, ("not-a-valid-uuid",))

    def test_empty_value_returns_empty(self):
        """Test empty value returns empty"""
        result = validate_uuid(None, None, ())
        assert result == ()

    def test_none_value_returns_none(self):
        """Test None value returns None"""
        result = validate_uuid(None, None, None)
        assert result is None


class TestValidateDescriptionFile:
    """Tests for description file validation callback"""

    def test_none_value_returns_none(self):
        """Test None value returns None"""
        result = validate_description_file(None, None, None)
        assert result is None

    def test_valid_file_returns_content(self):
        """Test valid file returns its content"""
        import os
        with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False) as f:
            f.write("Test description content")
            temp_path = f.name
        try:
            result = validate_description_file(None, None, temp_path)
            assert result == "Test description content"
        finally:
            os.unlink(temp_path)

    def test_nonexistent_file_raises_error(self):
        """Test nonexistent file raises BadParameter"""
        import click
        with pytest.raises(click.BadParameter) as exc_info:
            validate_description_file(None, None, "/nonexistent/file.txt")
        assert "File not found" in str(exc_info.value)

    def test_directory_raises_error(self):
        """Test directory path raises BadParameter"""
        import click
        with tempfile.TemporaryDirectory() as tmpdir:
            with pytest.raises(click.BadParameter) as exc_info:
                validate_description_file(None, None, tmpdir)
            assert "Not a file" in str(exc_info.value)


class TestPRCreateCommand:
    """Tests for bb pr create command with new CLI options"""

    @pytest.fixture
    def mock_pr_response(self):
        """Standard mock PR API response for create"""
        return {
            "id": 456,
            "title": "Test PR Title",
            "author": {"display_name": "Test User"},
            "description": "Test description",
            "state": "OPEN",
            "source": {
                "branch": {"name": "feature-branch"},
                "commit": {"hash": "abc123"},
                "repository": {"workspace": {"slug": "ws"}, "slug": "repo"},
            },
            "destination": {"commit": {"hash": "def456"}},
            "participants": [],
            "comment_count": 0,
            "created_on": "2024-01-15T10:30:00Z",
            "links": {"html": {"href": "https://bitbucket.org/ws/repo/pull-requests/456"}},
            "repository": {"workspace": {"slug": "ws"}, "slug": "repo"},
        }

    @pytest.fixture
    def mock_user_data(self):
        """Mock effective reviewer data"""
        return [
            {"uuid": "{reviewer-uuid-1}", "display_name": "Reviewer One"},
        ]

    def test_mutually_exclusive_reviewer_options(self):
        """Test that --reviewer, --default-reviewers, and --no-reviewers are mutually exclusive"""
        runner = CliRunner()
        
        with mock.patch("bb.utils.get_current_repo_slug") as mock_repo_slug:
            mock_repo_slug.return_value = Ok("ws/repo")
            
            # Test --reviewer + --default-reviewers
            result = runner.invoke(cli, [
                "pr", "create",
                "--title", "Test",
                "--description", "Test desc",
                "--reviewer", "{12345678-1234-1234-1234-123456789abc}",
                "--default-reviewers"
            ])
            # The output might have line breaks, so check for the key part
            assert "mutually" in result.output.lower() and "exclusive" in result.output.lower()

            # Test --reviewer + --no-reviewers
            result = runner.invoke(cli, [
                "pr", "create",
                "--title", "Test",
                "--description", "Test desc",
                "--reviewer", "{12345678-1234-1234-1234-123456789abc}",
                "--no-reviewers"
            ])
            assert "mutually" in result.output.lower() and "exclusive" in result.output.lower()

            # Test --default-reviewers + --no-reviewers
            result = runner.invoke(cli, [
                "pr", "create",
                "--title", "Test",
                "--description", "Test desc",
                "--default-reviewers",
                "--no-reviewers"
            ])
            assert "mutually" in result.output.lower() and "exclusive" in result.output.lower()

    def test_yes_requires_title(self):
        """Test that --yes requires --title"""
        runner = CliRunner()
        
        with mock.patch("bb.utils.get_current_repo_slug") as mock_repo_slug:
            mock_repo_slug.return_value = Ok("ws/repo")
            
            result = runner.invoke(cli, ["pr", "create", "--yes"])
            assert "--yes requires --title" in result.output

    def test_yes_requires_description(self):
        """Test that --yes mode requires description when title is provided"""
        runner = CliRunner()
        
        with mock.patch("bb.utils.get_current_repo_slug") as mock_repo_slug:
            mock_repo_slug.return_value = Ok("ws/repo")
            
            result = runner.invoke(cli, [
                "pr", "create",
                "--yes",
                "--title", "Test Title"
            ])
            assert "--yes mode requires --description or --description-file" in result.output

    def test_yes_requires_reviewer_specification(self):
        """Test that --yes mode requires reviewer specification"""
        runner = CliRunner()
        
        with mock.patch("bb.utils.get_current_repo_slug") as mock_repo_slug:
            mock_repo_slug.return_value = Ok("ws/repo")
            
            result = runner.invoke(cli, [
                "pr", "create",
                "--yes",
                "--title", "Test Title",
                "--description", "Test description"
            ])
            assert "--yes mode requires --reviewer, --default-reviewers, or --no-reviewers" in result.output

    def test_description_and_description_file_mutually_exclusive(self):
        """Test that --description and --description-file are mutually exclusive"""
        runner = CliRunner()
        
        with mock.patch("bb.utils.get_current_repo_slug") as mock_repo_slug:
            mock_repo_slug.return_value = Ok("ws/repo")
            
            import os
            with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False) as f:
                f.write("File description")
                temp_path = f.name
            
            try:
                result = runner.invoke(cli, [
                    "pr", "create",
                    "--title", "Test",
                    "--description", "CLI description",
                    "--description-file", temp_path
                ])
                assert "mutually exclusive" in result.output
            finally:
                os.unlink(temp_path)

    @mock.patch("bb.utils.get_current_repo_slug")
    @mock.patch("bb.cli.pr.get_current_branch")
    @mock.patch("bb.cli.pr.get_default_branch")
    @mock.patch("bb.cli.pr.get_current_diff_to_main")
    @mock.patch("bb.cli.pr.push_branch")
    @mock.patch("bb.models.repository.Repository.client")
    def test_create_with_title_and_description(
        self, mock_client, mock_push, mock_diff, mock_default_branch,
        mock_current_branch, mock_repo_slug, mock_pr_response
    ):
        """Test pr create with --title and --description bypasses editor"""
        mock_repo_slug.return_value = Ok("ws/repo")
        mock_current_branch.return_value = Ok("feature-branch")
        mock_default_branch.return_value = Ok("main")
        mock_diff.return_value = Ok("some diff content")
        mock_push.return_value = Ok(None)
        
        # Mock the client().post() to return the PR response
        mock_client_instance = mock.Mock()
        mock_client_instance.post.return_value = Ok(mock_pr_response)
        mock_client.return_value = mock_client_instance

        runner = CliRunner()
        result = runner.invoke(cli, [
            "pr", "create",
            "--title", "Test PR Title",
            "--description", "Test description",
            "--no-reviewers"
        ])

        assert result.exit_code == 0
        assert "Successfully created PR" in result.output

    @mock.patch("bb.utils.get_current_repo_slug")
    @mock.patch("bb.cli.pr.get_current_branch")
    @mock.patch("bb.cli.pr.get_default_branch")
    @mock.patch("bb.cli.pr.get_current_diff_to_main")
    @mock.patch("bb.cli.pr.push_branch")
    @mock.patch("bb.models.repository.Repository.client")
    def test_create_with_json_output(
        self, mock_client, mock_push, mock_diff, mock_default_branch,
        mock_current_branch, mock_repo_slug, mock_pr_response
    ):
        """Test pr create with --json outputs JSON"""
        mock_repo_slug.return_value = Ok("ws/repo")
        mock_current_branch.return_value = Ok("feature-branch")
        mock_default_branch.return_value = Ok("main")
        mock_diff.return_value = Ok("some diff content")
        mock_push.return_value = Ok(None)
        
        # Mock the client().post() to return the PR response
        mock_client_instance = mock.Mock()
        mock_client_instance.post.return_value = Ok(mock_pr_response)
        mock_client.return_value = mock_client_instance

        runner = CliRunner()
        result = runner.invoke(cli, [
            "pr", "create",
            "--title", "Test PR Title",
            "--description", "Test description",
            "--no-reviewers",
            "--json"
        ])

        assert result.exit_code == 0
        # Find JSON in output
        output_lines = result.output.strip().split("\n")
        json_start = next((i for i, line in enumerate(output_lines) if line.startswith("{")), None)
        assert json_start is not None
        json_output = "\n".join(output_lines[json_start:])
        parsed = json.loads(json_output)
        assert parsed["id"] == 456

    @mock.patch("bb.utils.get_current_repo_slug")
    @mock.patch("bb.cli.pr.get_current_branch")
    @mock.patch("bb.cli.pr.get_default_branch")
    @mock.patch("bb.cli.pr.get_current_diff_to_main")
    def test_create_dry_run(
        self, mock_diff, mock_default_branch,
        mock_current_branch, mock_repo_slug
    ):
        """Test pr create with --dry-run shows what would be created"""
        mock_repo_slug.return_value = Ok("ws/repo")
        mock_current_branch.return_value = Ok("feature-branch")
        mock_default_branch.return_value = Ok("main")
        mock_diff.return_value = Ok("some diff content")

        runner = CliRunner()
        result = runner.invoke(cli, [
            "pr", "create",
            "--title", "Test PR Title",
            "--description", "Test description",
            "--no-reviewers",
            "--dry-run",
            "--no-push"
        ])

        assert result.exit_code == 0
        assert "DRY RUN" in result.output
        assert "Test PR Title" in result.output
        assert "feature-branch" in result.output

    @mock.patch("bb.utils.get_current_repo_slug")
    @mock.patch("bb.cli.pr.get_current_branch")
    @mock.patch("bb.cli.pr.get_default_branch")
    @mock.patch("bb.cli.pr.get_current_diff_to_main")
    def test_create_dry_run_json(
        self, mock_diff, mock_default_branch,
        mock_current_branch, mock_repo_slug
    ):
        """Test pr create with --dry-run --json outputs JSON"""
        mock_repo_slug.return_value = Ok("ws/repo")
        mock_current_branch.return_value = Ok("feature-branch")
        mock_default_branch.return_value = Ok("main")
        mock_diff.return_value = Ok("some diff content")

        runner = CliRunner()
        result = runner.invoke(cli, [
            "pr", "create",
            "--title", "Test PR Title",
            "--description", "Test description",
            "--no-reviewers",
            "--dry-run",
            "--no-push",
            "--json"
        ])

        assert result.exit_code == 0
        parsed = json.loads(result.output)
        assert parsed["dry_run"] is True
        assert parsed["would_create"]["title"] == "Test PR Title"

    @mock.patch("bb.utils.get_current_repo_slug")
    @mock.patch("bb.cli.pr.get_current_branch")
    @mock.patch("bb.cli.pr.get_default_branch")
    @mock.patch("bb.cli.pr.get_current_diff_to_main")
    def test_create_no_push_skips_push(
        self, mock_diff, mock_default_branch,
        mock_current_branch, mock_repo_slug
    ):
        """Test pr create with --no-push skips push_branch"""
        mock_repo_slug.return_value = Ok("ws/repo")
        mock_current_branch.return_value = Ok("feature-branch")
        mock_default_branch.return_value = Ok("main")
        mock_diff.return_value = Ok("some diff content")

        with mock.patch("bb.cli.pr.push_branch") as mock_push:
            runner = CliRunner()
            result = runner.invoke(cli, [
                "pr", "create",
                "--title", "Test PR Title",
                "--description", "Test description",
                "--no-reviewers",
                "--no-push",
                "--dry-run"
            ])

            # push_branch should not have been called
            mock_push.assert_not_called()
            assert result.exit_code == 0

    @mock.patch("bb.utils.get_current_repo_slug")
    @mock.patch("bb.cli.pr.get_current_branch")
    @mock.patch("bb.cli.pr.get_default_branch")
    @mock.patch("bb.cli.pr.get_current_diff_to_main")
    @mock.patch("bb.cli.pr.push_branch")
    @mock.patch("bb.models.repository.Repository.get_effective_reviewers")
    @mock.patch("bb.models.repository.Repository.client")
    @mock.patch("bb.models.user.User.from_current_config")
    def test_create_with_default_reviewers(
        self, mock_current_user, mock_client, mock_effective, mock_push, mock_diff,
        mock_default_branch, mock_current_branch, mock_repo_slug, mock_pr_response
    ):
        """Test pr create with --default-reviewers auto-selects reviewers"""
        from bb.models import User
        
        mock_repo_slug.return_value = Ok("ws/repo")
        mock_current_branch.return_value = Ok("feature-branch")
        mock_default_branch.return_value = Ok("main")
        mock_diff.return_value = Ok("some diff content")
        mock_push.return_value = Ok(None)
        mock_current_user.return_value = mock.Mock(uuid="{current-user-uuid}")
        
        # Mock effective reviewers as a set of User objects
        mock_effective.return_value = Ok({
            User(uuid="{reviewer-uuid-1}", display_name="Reviewer One"),
        })
        
        # Mock the client().post() to return the PR response
        mock_client_instance = mock.Mock()
        mock_client_instance.post.return_value = Ok(mock_pr_response)
        mock_client.return_value = mock_client_instance

        runner = CliRunner()
        result = runner.invoke(cli, [
            "pr", "create",
            "--title", "Test PR Title",
            "--description", "Test description",
            "--default-reviewers"
        ])

        # Should succeed
        assert "Successfully created PR" in result.output or result.exit_code == 0

    @mock.patch("bb.utils.get_current_repo_slug")
    @mock.patch("bb.cli.pr.get_current_branch")
    @mock.patch("bb.cli.pr.get_default_branch")
    @mock.patch("bb.cli.pr.get_current_diff_to_main")
    @mock.patch("bb.cli.pr.push_branch")
    @mock.patch("bb.models.repository.Repository.client")
    def test_create_with_reviewer_uuids(
        self, mock_client, mock_push, mock_diff,
        mock_default_branch, mock_current_branch, mock_repo_slug, mock_pr_response
    ):
        """Test pr create with --reviewer specifies reviewers by UUID"""
        mock_repo_slug.return_value = Ok("ws/repo")
        mock_current_branch.return_value = Ok("feature-branch")
        mock_default_branch.return_value = Ok("main")
        mock_diff.return_value = Ok("some diff content")
        mock_push.return_value = Ok(None)
        
        # Mock the client().post() to return the PR response
        mock_client_instance = mock.Mock()
        mock_client_instance.post.return_value = Ok(mock_pr_response)
        mock_client.return_value = mock_client_instance

        runner = CliRunner()
        result = runner.invoke(cli, [
            "pr", "create",
            "--title", "Test PR Title",
            "--description", "Test description",
            "--reviewer", "12345678-1234-1234-1234-123456789abc",
            "--reviewer", "87654321-4321-4321-4321-cba987654321"
        ])

        assert result.exit_code == 0

    @mock.patch("bb.utils.get_current_repo_slug")
    @mock.patch("bb.cli.pr.get_current_branch")
    @mock.patch("bb.cli.pr.get_default_branch")
    @mock.patch("bb.cli.pr.get_current_diff_to_main")
    def test_create_no_changes_error(
        self, mock_diff, mock_default_branch,
        mock_current_branch, mock_repo_slug
    ):
        """Test pr create fails when there are no changes"""
        mock_repo_slug.return_value = Ok("ws/repo")
        mock_current_branch.return_value = Ok("feature-branch")
        mock_default_branch.return_value = Ok("main")
        mock_diff.return_value = Ok("")  # No diff

        runner = CliRunner()
        result = runner.invoke(cli, [
            "pr", "create",
            "--title", "Test PR Title",
            "--description", "Test description",
            "--no-reviewers"
        ])

        assert "no changes on local branch" in result.output.lower()

    @mock.patch("bb.utils.get_current_repo_slug")
    @mock.patch("bb.cli.pr.get_current_branch")
    @mock.patch("bb.cli.pr.get_default_branch")
    @mock.patch("bb.cli.pr.get_current_diff_to_main")
    def test_create_no_changes_json_error(
        self, mock_diff, mock_default_branch,
        mock_current_branch, mock_repo_slug
    ):
        """Test pr create with --json outputs error as JSON when no changes"""
        mock_repo_slug.return_value = Ok("ws/repo")
        mock_current_branch.return_value = Ok("feature-branch")
        mock_default_branch.return_value = Ok("main")
        mock_diff.return_value = Ok("")  # No diff

        runner = CliRunner()
        result = runner.invoke(cli, [
            "pr", "create",
            "--title", "Test PR Title",
            "--description", "Test description",
            "--no-reviewers",
            "--json"
        ])

        parsed = json.loads(result.output)
        assert "error" in parsed
        assert "no changes" in parsed["error"].lower()

    def test_create_invalid_uuid_format(self):
        """Test pr create rejects invalid UUID format"""
        runner = CliRunner()
        
        with mock.patch("bb.utils.get_current_repo_slug") as mock_repo_slug:
            mock_repo_slug.return_value = Ok("ws/repo")
            
            result = runner.invoke(cli, [
                "pr", "create",
                "--title", "Test",
                "--description", "Test desc",
                "--reviewer", "not-a-valid-uuid"
            ])
            
            assert result.exit_code != 0
            assert "Invalid UUID format" in result.output

    @mock.patch("bb.utils.get_current_repo_slug")
    @mock.patch("bb.cli.pr.get_current_branch")
    @mock.patch("bb.cli.pr.get_default_branch")
    @mock.patch("bb.cli.pr.get_current_diff_to_main")
    @mock.patch("bb.cli.pr.push_branch")
    def test_create_push_error_json(
        self, mock_push, mock_diff, mock_default_branch,
        mock_current_branch, mock_repo_slug
    ):
        """Test pr create with --json outputs push error as JSON"""
        from bb.exceptions import GitPushRejectedException
        
        mock_repo_slug.return_value = Ok("ws/repo")
        mock_current_branch.return_value = Ok("feature-branch")
        mock_default_branch.return_value = Ok("main")
        mock_diff.return_value = Ok("some diff content")
        
        # Create a mock that raises the exception when .unwrap() is called
        mock_push.return_value = mock.Mock()
        mock_push.return_value.unwrap.side_effect = GitPushRejectedException("Push rejected")

        runner = CliRunner()
        result = runner.invoke(cli, [
            "pr", "create",
            "--title", "Test PR Title",
            "--description", "Test description",
            "--no-reviewers",
            "--json"
        ])

        # The output should contain JSON error
        parsed = json.loads(result.output)
        assert "error" in parsed

    @mock.patch("bb.utils.get_current_repo_slug")
    @mock.patch("bb.cli.pr.get_current_branch")
    @mock.patch("bb.cli.pr.get_default_branch")
    @mock.patch("bb.cli.pr.get_current_diff_to_main")
    @mock.patch("bb.cli.pr.push_branch")
    @mock.patch("bb.models.repository.Repository.client")
    def test_create_full_non_interactive_workflow(
        self, mock_client, mock_push, mock_diff, mock_default_branch,
        mock_current_branch, mock_repo_slug, mock_pr_response
    ):
        """Test complete non-interactive PR creation workflow"""
        mock_repo_slug.return_value = Ok("ws/repo")
        mock_current_branch.return_value = Ok("feature-branch")
        mock_default_branch.return_value = Ok("main")
        mock_diff.return_value = Ok("some diff content")
        mock_push.return_value = Ok(None)
        
        # Mock the client().post() to return the PR response
        mock_client_instance = mock.Mock()
        mock_client_instance.post.return_value = Ok(mock_pr_response)
        mock_client.return_value = mock_client_instance

        runner = CliRunner()
        result = runner.invoke(cli, [
            "pr", "create",
            "--yes",
            "--title", "Automated PR",
            "--description", "Created by automation",
            "--no-reviewers",
            "--json"
        ])

        assert result.exit_code == 0
        # Find JSON in output
        output_lines = result.output.strip().split("\n")
        json_start = next((i for i, line in enumerate(output_lines) if line.startswith("{")), None)
        assert json_start is not None
        json_output = "\n".join(output_lines[json_start:])
        parsed = json.loads(json_output)
        assert parsed["id"] == 456

    @mock.patch("bb.utils.get_current_repo_slug")
    @mock.patch("bb.cli.pr.get_current_branch")
    @mock.patch("bb.cli.pr.get_default_branch")
    @mock.patch("bb.cli.pr.get_current_diff_to_main")
    @mock.patch("bb.cli.pr.push_branch")
    @mock.patch("bb.models.repository.Repository.client")
    def test_create_with_description_file(
        self, mock_client, mock_push, mock_diff, mock_default_branch,
        mock_current_branch, mock_repo_slug, mock_pr_response
    ):
        """Test pr create with --description-file reads from file"""
        mock_repo_slug.return_value = Ok("ws/repo")
        mock_current_branch.return_value = Ok("feature-branch")
        mock_default_branch.return_value = Ok("main")
        mock_diff.return_value = Ok("some diff content")
        mock_push.return_value = Ok(None)
        
        # Mock the client().post() to return the PR response
        mock_client_instance = mock.Mock()
        mock_client_instance.post.return_value = Ok(mock_pr_response)
        mock_client.return_value = mock_client_instance

        import os
        with tempfile.NamedTemporaryFile(mode='w', suffix='.md', delete=False) as f:
            f.write("# PR Description\n\nThis is from a file.")
            temp_path = f.name
        
        try:
            runner = CliRunner()
            result = runner.invoke(cli, [
                "pr", "create",
                "--title", "Test PR Title",
                "--description-file", temp_path,
                "--no-reviewers"
            ])

            assert result.exit_code == 0
            assert "Successfully created PR" in result.output
        finally:
            os.unlink(temp_path)
