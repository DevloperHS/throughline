from throughline.ingest.urlnorm import content_hash, normalize_url


def test_normalize_strips_tracking_fragment_slash_and_sorts():
    a = "HTTPS://Example.COM/News/Story/?utm_source=x&b=2&a=1&fbclid=z#top"
    assert normalize_url(a) == "https://example.com/News/Story?a=1&b=2"


def test_same_article_variants_match():
    u1 = "https://example.com/a/?ref=tw&gclid=1"
    u2 = "https://EXAMPLE.com:443/a#frag"
    assert normalize_url(u1) == normalize_url(u2)


def test_root_and_port_kept():
    assert normalize_url("http://example.com/") == "http://example.com"
    assert normalize_url("http://example.com:8080/x") == "http://example.com:8080/x"


def test_content_hash_ignores_case_and_whitespace():
    assert content_hash("Hello   World\n") == content_hash("hello world")
    assert content_hash("hello world") != content_hash("hello there")
