"""Shared provider adapters for external services.

Provides :class:`ProviderAdapter` (abstract base), and concrete adapter
implementations for GitHub, GitLab, Jira, and Notion with consistent
authentication, rate limiting, and error handling.

Validates: Requirements 13.1, 13.2, 13.3, 13.4, 13.5
"""

from automation_platform.core.provider_adapters.base import ProviderAdapter
from automation_platform.core.provider_adapters.github import GitHubProviderAdapter
from automation_platform.core.provider_adapters.gitlab import GitLabProviderAdapter
from automation_platform.core.provider_adapters.jira import JiraProviderAdapter
from automation_platform.core.provider_adapters.notion import NotionProviderAdapter

__all__ = [
    "ProviderAdapter",
    "GitHubProviderAdapter",
    "GitLabProviderAdapter",
    "JiraProviderAdapter",
    "NotionProviderAdapter",
]
