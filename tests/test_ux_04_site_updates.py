"""Site content management remains limited to Site Administrators and CEO."""
from ux_04_fixtures import client_for, fixtures


def test_changelog_preserves_articles_and_enforces_publication():
    import app as A
    from site_update_catalogue import UPDATES

    accounts = fixtures(A)
    path = "/api/staff/site-updates"
    public = "/api/site-updates"
    visitor = A.app.test_client()
    assert visitor.get(public).json["articles"] == UPDATES
    article = dict(title="UX-04 synthetic update", body="<script>Plain text.</script>", kind="improvement", state="draft")
    for role in ("pilot", "observer", "dispatcher", "observer_dispatcher", "expeditor"):
        reader = client_for(A, accounts[role])
        assert reader.get(path).status_code == 403
        assert reader.post(path, json=article).status_code == 403
    assert visitor.get(path).status_code == 401
    for role in ("site", "site_observer", "ceo"):
        reader = client_for(A, accounts[role])
        assert reader.get(path).status_code == 200
        assert reader.get(path, headers={"Origin": "https://example.com", "Sec-Fetch-Site": "cross-site"}).status_code == 403

    site = client_for(A, accounts["site"])
    ceo = client_for(A, accounts["ceo"])
    company_news = site.get("/api/staff/news").json
    result = site.post(path, json=article)
    assert result.status_code == 200
    draft = result.json["articles"][0]
    assert draft["state"] == "draft" and draft["body"] == article["body"]
    assert visitor.get(public).json["articles"] == UPDATES
    published = ceo.post(path, json=dict(article, id=draft["id"], state="published"))
    assert published.status_code == 200
    assert visitor.get(public).json["articles"][0] == {key:value for key,value in draft.items() if key != "state"}
    assert site.get("/api/staff/news").json == company_news
    assert site.post(path, json=dict(article, id=draft["id"], state="archived")).status_code == 200
    assert visitor.get(public).json["articles"] == UPDATES
    assert site.post(path, json=dict(article, body=" ", state="published")).status_code == 400
