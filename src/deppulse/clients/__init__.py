"""Upstream HTTP clients for package mapping and GitHub enrichment."""

from deppulse.clients.github import GitHubEnrichmentClient
from deppulse.clients.mapping import (
    PackageMapperClient,
    deduplicate_repo_slugs,
    normalize_repo_url,
)

__all__ = [
    "GitHubEnrichmentClient",
    "PackageMapperClient",
    "deduplicate_repo_slugs",
    "normalize_repo_url",
]
