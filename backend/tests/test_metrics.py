def test_requests_are_labelled_with_the_route_template(client):
    client.get("/api/v1/chatbots/00000000-0000-0000-0000-000000000001")
    client.post("/api/v1/auth/login", json={"email": "a@b.co", "password": "wrong-password"})
    body = client.get("/metrics").text
    assert 'path="/api/v1/chatbots/{chatbot_id}"' in body
    assert 'path="/api/v1/auth/login"' in body
    assert "00000000-0000-0000-0000-000000000001" not in body
