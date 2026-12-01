def test_languages_endpoint_puts_primary_languages_first(client):
    response = client.get("/api/languages")

    assert response.status_code == 200
    languages = response.json()
    assert len(languages) == 102
    assert [language["code"] for language in languages[:2]] == ["zh", "en"]
    assert languages[0] == {"code": "zh", "en_name": "Chinese", "zh_name": "中文"}
