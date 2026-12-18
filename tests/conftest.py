"""Shared pytest fixtures: the synthetic book and the fixtures folder."""

from pathlib import Path

import pytest

from fixtures.parser_book import write_book

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixtures_dir() -> Path:
    """The folder holding the committed synthetic fixtures."""
    return FIXTURES_DIR


@pytest.fixture
def book_path(tmp_path: Path) -> Path:
    """A gzip-compressed synthetic book, as GnuCash saves by default."""
    return write_book(tmp_path / "book.gnucash", gzip=True)


@pytest.fixture
def plain_book_path(tmp_path: Path) -> Path:
    """The same synthetic book saved as plain XML."""
    return write_book(tmp_path / "plain-book.gnucash", gzip=False)
