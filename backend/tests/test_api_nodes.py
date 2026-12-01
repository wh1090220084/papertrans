from app.models import Translation


def _create_node(client, name: str = "多模态"):
    return client.post("/api/nodes", json={"name": name})


def test_node_create_list_rename_and_duplicate(client):
    created = _create_node(client)
    assert created.status_code == 201
    node = created.json()

    listed = client.get("/api/nodes")
    assert listed.status_code == 200
    assert listed.json() == [node]

    duplicate = _create_node(client)
    assert duplicate.status_code == 409

    renamed = client.patch(f"/api/nodes/{node['id']}", json={"name": "多模态论文"})
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "多模态论文"


def test_delete_node_moves_translations_to_uncategorized(client):
    node = _create_node(client).json()
    with client.app.state.session_factory() as session:
        translation = Translation(
            title="Paper",
            source_kind="url",
            source_value="https://example.com/paper.pdf",
            target_language_code="vi",
            target_language_name_zh="越南语",
            target_language_name_en="Vietnamese",
            node_id=node["id"],
            status="queued",
            progress=0,
        )
        session.add(translation)
        session.commit()
        translation_id = translation.id

    deleted = client.delete(f"/api/nodes/{node['id']}")
    assert deleted.status_code == 204

    with client.app.state.session_factory() as session:
        stored = session.get(Translation, translation_id)
        assert stored is not None
        assert stored.node_id is None


def test_node_name_is_required_and_missing_node_is_not_found(client):
    assert _create_node(client, " ").status_code == 422
    assert client.patch("/api/nodes/missing", json={"name": "Name"}).status_code == 404
    assert client.delete("/api/nodes/missing").status_code == 404
