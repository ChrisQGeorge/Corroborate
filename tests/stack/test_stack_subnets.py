"""Subnet allocation for test instances (no docker needed)."""
import ipaddress

import pytest

import stacklib


def nets(*cidrs):
    return [ipaddress.ip_network(c) for c in cidrs]


def test_subnets_are_distinct_and_inside_the_private_range():
    got = nets(*stacklib.free_subnets(10, []))
    assert len(set(got)) == 10
    assert all(n.prefixlen == 28 and n.subnet_of(ipaddress.ip_network("172.16.0.0/12")) for n in got)


def test_used_ranges_are_skipped():
    used = nets("172.30.0.0/16", "172.31.0.0/28")
    assert stacklib.free_subnets(2, used, start=0) == ["172.31.0.16/28", "172.31.0.32/28"]


def test_an_exhausted_pool_is_an_error():
    with pytest.raises(stacklib.StackError):
        stacklib.free_subnets(1, nets("172.16.0.0/12"))
