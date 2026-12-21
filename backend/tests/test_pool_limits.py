"""All worker processes together must stay under PostgreSQL's default of 100 connections."""

import pytest

from backend.app.preferences import pool_limits


@pytest.mark.parametrize("workers", [1, 2, 3, 4, 8, 16])
def test_every_worker_pool_fits_under_the_database_limit(workers):
    size, overflow = pool_limits(workers)
    assert workers * (size + overflow) <= 80
    assert size >= 1 and overflow >= 0


def test_a_single_worker_keeps_a_pool_as_large_as_its_thread_pool():
    size, overflow = pool_limits(1)
    assert size + overflow == 40
