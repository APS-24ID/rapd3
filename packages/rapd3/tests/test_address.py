"""Redis addresses: one server, or Sentinels and the master's name (decision 39, amended)."""

import pytest

from rapd3.bus.address import parse


def test_one_server():
    a = parse("redis://rapd3-hub@db.example.org:6380/2")
    assert (a.hosts, a.tls, a.master, a.db, a.username) == (
        (("db.example.org", 6380),),
        False,
        None,
        2,
        "rapd3-hub",
    )
    assert not a.sentinel
    assert parse("rediss://h").hosts == (("h", 6379),) and parse("rediss://h").tls
    assert a.url(user=False) == "redis://db.example.org:6380/2"


def test_sentinels_and_the_masters_name():
    url = "rediss+sentinel://rapd3-hub@s1:26380,s2,[::1]:5000/rapd3-primary/1?sentinel_user=watch"
    a = parse(url)
    assert a.hosts == (("s1", 26380), ("s2", 26379), ("::1", 5000))
    assert (a.tls, a.master, a.db, a.username, a.sentinel_user) == (
        True,
        "rapd3-primary",
        1,
        "rapd3-hub",
        "watch",
    )
    assert parse(a.url()) == a
    told = a.without_user()
    assert told.username is None and "rapd3-hub" not in told.url()
    assert parse("redis+sentinel://s1/m").db == 0


@pytest.mark.parametrize(
    "url, problem",
    [
        ("http://h", "starts"),
        ("redis://u:secret@h", "never the password"),
        ("redis://a,b/0", "Sentinels"),
        ("redis+sentinel://s1", "master"),
        ("redis://h/x", "database"),
        ("redis+sentinel://s1/m/0?colour=red", "unknown"),
        ("redis://h:port", "HOST:PORT"),
    ],
)
def test_wrong_addresses_say_why(url, problem):
    with pytest.raises(ValueError, match=problem):
        parse(url)
