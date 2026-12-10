"""Serving a stored photo."""


def test_serves_a_stored_photo_as_jpeg_with_long_cache(client, photos, jpeg_bytes):
    jpeg = jpeg_bytes(size=(40, 30))
    photo_id = photos.put(jpeg)

    response = client.get(f"/photos/{photo_id}.jpg")

    assert response.status_code == 200
    assert response.mimetype == "image/jpeg"
    assert response.data == jpeg
    assert response.headers["Cache-Control"] == "public, max-age=31536000, immutable"


def test_404_for_a_missing_photo(client):
    assert client.get(f"/photos/{'0' * 32}.jpg").status_code == 404


def test_404_for_a_malformed_id(client):
    assert client.get("/photos/not-an-id.jpg").status_code == 404
    assert client.get("/photos/../secrets.jpg").status_code == 404
