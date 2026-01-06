"""Tests for PR CLI commands and model methods"""

import json
from unittest import mock

import pytest
from click.testing import CliRunner

from bb.cli.main import cli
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
