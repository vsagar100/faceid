"""API integration checks for the complete workspace; no synthetic accuracy claims."""
import base64
import time
from tests_helpers import client_fixture, jpeg


def test_snapshot_enrollment_reference_and_human_review(tmp_path):
    _, store, app, client = client_fixture(tmp_path)
    with client:
        first = client.post('/api/image', content=jpeg(), headers={'Content-Type': 'image/jpeg'})
        assert first.status_code == 200
        assert first.json()['readiness']['ready'] is True
        assert first.json()['faces'][0]['samples'] == 1
        assert client.post('/api/enroll', json={'participant': 'P001', 'consent': True}).status_code == 200
        details = client.get('/api/status').json()['participant_details']
        assert details[0]['source'] == 'image'
        assert base64.b64decode(details[0]['reference']).startswith(b'\xff\xd8')
        assert b'reference' not in (tmp_path / 'gallery.enc').read_bytes()
        assert 'embedding' not in details[0]
        result = client.post('/api/image', content=jpeg(), headers={'Content-Type': 'image/jpeg'}).json()
        event = result['pending'][0]
        assert event['reference'] == details[0]['reference']
        assert event['source'] == 'image' and event['samples'] == 1
        assert client.post(f"/api/review/{event['id']}", json={'action': 'confirm'}).json()['result'] == 'demonstrative_alert'
        status = client.get('/api/status').json()
        assert status['summary']['reviewed'] == 1 and status['summary']['confirmed'] == 1
        export = client.get('/api/export').json()
        assert export['summary']['processed'] == 2
        def keys(value):
            if isinstance(value, dict):
                return set(value) | set().union(*(keys(child) for child in value.values()))
            if isinstance(value, list):
                return set().union(*(keys(child) for child in value))
            return set()
        assert not {'evidence', 'embedding', 'reference'} & keys(export)
        assert client.delete('/api/participants/P001').status_code == 200
        assert client.get('/api/status').json()['participant_details'] == []


def test_snapshot_does_not_turn_into_multiframe_camera_evidence(tmp_path):
    _, _, _, client = client_fixture(tmp_path)
    with client:
        for _ in range(3):
            image = client.post('/api/image', content=jpeg(), headers={'Content-Type': 'image/jpeg'}).json()
            assert image['faces'][0]['samples'] == 1
        camera = client.post('/api/frame', content=jpeg(), headers={'Content-Type': 'image/jpeg'}).json()
        assert camera['faces'][0]['samples'] == 1 and not camera['readiness']['ready']


def test_camera_stop_keeps_pending_review_but_reset_clears_it(tmp_path):
    _, _, _, client = client_fixture(tmp_path)
    with client:
        client.post('/api/image', content=jpeg(), headers={'Content-Type': 'image/jpeg'})
        client.post('/api/enroll', json={'participant': 'P001', 'consent': True})
        client.post('/api/image', content=jpeg(), headers={'Content-Type': 'image/jpeg'})
        client.post('/api/capture/stop')
        status = client.get('/api/status').json()
        assert status['pending'] and not status['readiness']['ready']
        client.post('/api/reset')
        assert client.get('/api/status').json()['pending'] == []


def test_snapshot_expiration_and_reference_deletion(tmp_path):
    _, store, app, client = client_fixture(tmp_path)
    with client:
        client.post('/api/image', content=jpeg(), headers={'Content-Type': 'image/jpeg'})
        app.state.session.latest_at = time.monotonic() - 121
        assert client.post('/api/enroll', json={'participant': 'P001', 'consent': True}).status_code == 409
        status = client.get('/api/status').json()
        assert not status['readiness']['ready'] and app.state.session.latest_reference is None
