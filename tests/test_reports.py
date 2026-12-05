"""Report persistence, lifecycle, embedded Excel evidence and export integrity."""
from io import BytesIO
from zipfile import ZipFile
import time
import pytest
from openpyxl import load_workbook
from face_research.app import create_app
from face_research.storage import Store
from fastapi.testclient import TestClient
from tests_helpers import client_fixture, jpeg


def post_image(client):
    result = client.post('/api/image', content=jpeg(), headers={'Content-Type': 'image/jpeg'})
    assert result.status_code == 200, result.text
    return result.json()


def enrolled(tmp_path, capture=False):
    engine, store, app, client = client_fixture(tmp_path)
    if capture:
        assert client.put('/api/reports/settings', json={'capture_enabled': True}).status_code == 200
    post_image(client)
    assert client.post('/api/enroll', json={'participant': 'P001', 'consent': True}).status_code == 200
    return engine, store, app, client


def test_default_is_ephemeral_and_live_export_embeds_images(tmp_path):
    _, store, _, client = enrolled(tmp_path)
    result = post_image(client)
    event = result['pending'][0]['id']
    assert store.reports.state()['saved_count'] == 0
    rows = client.get('/api/reports').json()['records']
    assert rows[0]['id'] == event and not rows[0]['saved']
    response = client.post('/api/reports/export', json={'ids': [event]})
    assert response.status_code == 200
    assert 'spreadsheetml.sheet' in response.headers['content-type']
    assert response.headers['cache-control'] == 'no-store'
    book = load_workbook(BytesIO(response.content))
    assert book.sheetnames == ['Overview', 'Review evidence', 'Report panels', 'Provenance']
    assert len(book['Review evidence']._images) == 2
    assert len(book['Report panels']._images) == 2
    assert book['Review evidence']['B2'].value == 'P001'
    assert book['Review evidence']['C2'].value == 'Pending review'
    assert book['Review evidence']['G2'].value == pytest.approx(1)
    assert book['Provenance']['A2'].value == event
    with ZipFile(BytesIO(response.content)) as archive:
        assert len([name for name in archive.namelist() if name.startswith('xl/media/')]) == 4
        assert not any('externalLinks' in name for name in archive.namelist())
    assert store.reports.state()['saved_count'] == 0  # Explicit download does not silently retain evidence.


def test_capture_saves_outcome_and_images_across_restart(tmp_path):
    engine, store, _, client = enrolled(tmp_path, capture=True)
    event = post_image(client)['pending'][0]['id']
    client.put(f'/api/reports/{event}/notes', json={'reviewer': 'Researcher 1', 'notes': 'ZZ_SENTINEL_NOTE'})
    assert client.post(f'/api/review/{event}', json={'action': 'confirm'}).status_code == 200
    assert client.get('/api/status').json()['pending'] == []
    payload = (tmp_path / 'reviews.sqlite3').read_bytes()
    assert b'P001' not in payload and b'ZZ_SENTINEL_NOTE' not in payload
    loaded = Store(tmp_path, engine.model_id)
    app = create_app(engine, loaded, 'again')
    restarted = TestClient(app, base_url='http://127.0.0.1', headers={'X-Research-Token': 'again'})
    record = restarted.get(f'/api/reports/{event}').json()
    assert record['status'] == 'confirmed' and record['reference'] and record['evidence']
    assert record['reviewer'] == 'Researcher 1' and record['notes'] == 'ZZ_SENTINEL_NOTE'
    assert record['reviewed_at']
    assert loaded.reports.state()['capture_enabled'] is True


def test_manual_save_preserves_expired_evidence_without_allowing_late_review(tmp_path):
    _, store, app, client = enrolled(tmp_path)
    event = post_image(client)['pending'][0]['id']
    assert client.post('/api/reports/save-pending').json()['saved'] == 1
    app.state.session.pending[event]['created'] = time.monotonic() - 121
    record = client.get(f'/api/reports/{event}').json()
    assert record['status'] == 'expired' and record['evidence']
    assert client.post(f'/api/review/{event}', json={'action': 'confirm'}).status_code == 404
    assert store.reports.state()['capture_enabled'] is False


def test_unsaved_expired_evidence_is_not_recreated(tmp_path):
    _, _, app, client = enrolled(tmp_path)
    event = post_image(client)['pending'][0]['id']
    app.state.session.pending[event]['created'] = time.monotonic() - 121
    assert client.get(f'/api/reports/{event}').status_code == 404
    assert client.post('/api/reports/export', json={'ids': [event]}).status_code == 409


def test_clearing_capture_retains_opted_in_report_and_marks_state(tmp_path):
    _, _, _, client = enrolled(tmp_path, capture=True)
    event = post_image(client)['pending'][0]['id']
    client.post('/api/reset')
    record = client.get(f'/api/reports/{event}').json()
    assert record['status'] == 'cleared' and record['evidence']
    assert not record['reviewed_at']


def test_participant_deletion_purges_associated_report_images(tmp_path):
    _, store, _, client = enrolled(tmp_path, capture=True)
    event = post_image(client)['pending'][0]['id']
    assert client.delete('/api/participants/P001').status_code == 200
    assert store.reports.all() == []
    assert client.get(f'/api/reports/{event}').status_code == 404


def test_deleting_evidence_does_not_delete_participant(tmp_path):
    _, store, _, client = enrolled(tmp_path, capture=True)
    event = post_image(client)['pending'][0]['id']
    assert client.delete(f'/api/reports/{event}').status_code == 200
    assert client.get('/api/reports').json()['records'] == []
    assert 'P001' in store.records
    assert client.post('/api/reports/export', json={'ids': [event]}).status_code == 409


def test_filter_selection_and_formula_like_notes(tmp_path):
    _, _, _, client = enrolled(tmp_path, capture=True)
    first = post_image(client)['pending'][0]['id']
    client.post(f'/api/review/{first}', json={'action': 'reject'})
    second = post_image(client)['pending'][0]['id']
    client.put(f'/api/reports/{second}/notes', json={'reviewer': '=1+1', 'notes': '=HYPERLINK("https://example.com", "unsafe")'})
    client.post(f'/api/review/{second}', json={'action': 'uncertain'})
    filtered = client.get('/api/reports?search=P001&status=uncertain&source=image').json()
    assert [row['id'] for row in filtered['records']] == [second]
    response = client.post('/api/reports/export', json={'ids': [second], 'title': '=1+1', 'prepared_by': '=1+2'})
    book = load_workbook(BytesIO(response.content))
    assert book['Review evidence'].max_row == 2
    assert book['Review evidence']['C2'].value == 'Uncertain'
    assert book['Overview']['A1'].value == '=1+1'
    assert book['Provenance']['J2'].value == '=1+1'
    assert not any(cell.data_type == 'f' for sheet in book for row in sheet for cell in row)
    assert client.get('/api/reports?status=invalid').status_code == 422
    assert client.get('/api/reports?date_from=2026-12-10&date_to=2026-01-01').status_code == 422
    assert client.get('/api/reports?date_from=not-a-date').status_code == 422
    assert client.get('/api/reports?date_from=20261205').status_code == 422
    assert client.post('/api/reports/export', json={'ids': []}).status_code == 422


def test_capacity_failure_keeps_live_review_working(tmp_path, monkeypatch):
    import face_research.evidence as archive_module
    monkeypatch.setattr(archive_module, 'MAX_RECORDS', 1)
    _, store, _, client = enrolled(tmp_path, capture=True)
    first = post_image(client)['pending'][0]['id']
    second = post_image(client)['pending'][-1]['id']
    assert store.reports.state()['saved_count'] == 1
    assert client.get('/api/status').json()['reports']['warning']
    assert client.post('/api/reports/save-pending').status_code == 409
    assert client.post(f'/api/review/{second}', json={'action': 'reject'}).status_code == 200
    assert client.get(f'/api/reports/{first}').status_code == 200
    client.delete('/api/participants/P001')
    assert not client.get('/api/status').json()['reports']['warning']


def test_report_api_requires_auth_and_valid_settings(tmp_path):
    _, _, _, client = enrolled(tmp_path)
    assert client.get('/api/reports', headers={'X-Research-Token': 'wrong'}).status_code == 401
    assert client.post('/api/reports/export', json={}, headers={'Origin': 'https://other.example'}).status_code == 403
    assert client.put('/api/reports/settings', json={'capture_enabled': 'true'}).status_code == 422
    assert client.post('/api/reports/export', json={}).status_code == 409
