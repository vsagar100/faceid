import io
import json
import zipfile
import numpy as np
import pytest
from face_research.core import identify, Policy, Track
from face_research.storage import Store
from face_research.telemetry import OperationalLog
from face_research import experiments
from tests_helpers import client_fixture, jpeg


def vector(index=0):
    value = np.zeros(128); value[index] = 1
    return value


def start(client, **extra):
    response = client.post('/api/experiments/start', json={'label':'Controlled fixture', 'consent':True, **extra})
    assert response.status_code == 200, response.text
    return response.json()['id']


def test_multiview_uses_distinct_identity_runner_up_and_preserves_threshold():
    gallery = {'P001': [vector(), vector(1)], 'P002': vector(2)}
    match = identify(vector(1), gallery, Policy())
    assert match['participant'] == 'P001' and match['view_index'] == 1
    assert match['gap'] == 1
    assert identify(vector(3), gallery, Policy())['status'] == 'unknown'
    assert Policy().threshold == .45


def test_multiview_store_migrates_legacy_cache_and_is_bounded(tmp_path):
    store = Store(tmp_path,'test')
    store.enroll('P001',vector(),True,view_label='left')
    assert store.views(store.records['P001'])[0]['label'] == 'left'
    assert store.gallery()['P001'].shape == (128,)
    previous = store.gallery_version
    with pytest.raises(ValueError): store.add_view('P001',vector(1),False,None,'image','left')
    store.add_view('P001',vector(1),True,None,'image','left')
    assert store.gallery_version != previous
    assert store.gallery()['P001'].shape == (2,128)
    assert Store(tmp_path,'test').participants()[0]['view_count'] == 2
    for _ in range(3): store.add_view('P001',vector(1),True,None,'image','right')
    with pytest.raises(ValueError): store.add_view('P001',vector(),True,None,'image','up')


def test_recent_quality_weighted_template_reduces_stale_evidence():
    track = Track(1,[0,0,100,100],0)
    for _ in range(8): track.vectors.append(vector()); track.weights.append(.1)
    for _ in range(4): track.vectors.append(vector(1)); track.weights.append(1.)
    assert track.template()[1] > .95


def test_camera_never_reuses_an_old_identity_for_an_unmatched_current_frame(tmp_path):
    engine,store,app,client = client_fixture(tmp_path)
    store.enroll('P001',vector(),True)
    for _ in range(3): response = client.post('/api/frame',content=jpeg(),headers={'Content-Type':'image/jpeg'})
    assert response.json()['faces'][0]['status'] == 'candidate'
    old = engine.analyze
    def unmatched(image):
        values = old(image)
        values[0]['embedding'] = .4*vector() + np.sqrt(.84)*vector(1)
        return values
    engine.analyze = unmatched
    face = client.post('/api/frame',content=jpeg(),headers={'Content-Type':'image/jpeg'}).json()['faces'][0]
    assert face['status'] == 'insufficient_evidence'
    assert face['participant'] is None
    assert face['current_frame_decision']['status'] == 'unknown'


def test_recorded_evidence_encrypts_all_outcomes_and_exports_without_templates(tmp_path):
    engine,store,app,client = client_fixture(tmp_path)
    store.enroll('P001',vector(),True)
    session = start(client,participants=['P001'],pose='left',lighting='backlit')
    assert 'gallery_snapshot' not in json.dumps(client.get('/api/status').json())
    assert client.post('/api/enroll',json={'participant':'P002','consent':True}).status_code == 409
    engine.analyze = lambda image: []
    response = client.post('/api/image',content=jpeg(),headers={'Content-Type':'image/jpeg','X-Capture-UTC':'2026-12-12T10:00:00Z'})
    assert response.status_code == 200
    evidence = response.json()['recorded_evidence']
    assert evidence['snapshot']
    frame = evidence['frame_id']
    events = store.experiments.events(session)
    assert events[0]['request_id'] == response.headers['x-request-id']
    assert events[0]['browser_capture_utc'] == '2026-12-12T10:00:00Z'
    assert client.get(f'/api/experiments/{session}/frames/{frame}/original').content == jpeg()
    assert client.get(f'/api/experiments/{session}/export').status_code == 409
    listing = client.get(f'/api/experiments/{session}/frames').json()
    assert listing['total_snapshots'] == 1 and 'gallery_snapshot' not in listing['config']
    assert client.post('/api/reset').status_code == 200
    assert store.experiments.active == session  # UI reset cannot erase a test.
    client.post('/api/experiments/stop')
    assert client.post(f'/api/experiments/{session}/verify').json()['verified']
    archive = zipfile.ZipFile(io.BytesIO(client.get(f'/api/experiments/{session}/export').content))
    assert archive.read(f'captures/{frame}-original.jpg') == jpeg()
    assert 'no_face' in archive.read('observations.csv').decode()
    assert 'embedding' not in archive.read('session.json').decode()
    assert 'local.key' not in archive.namelist()
    assert 'SHA256SUMS.txt' in archive.namelist()
    for path in (tmp_path/'experiments'/session).glob('*.enc'):
        assert not path.read_bytes().startswith(b'\xff\xd8')
    assert b'Controlled fixture' not in (tmp_path/'experiments'/'ledger.sqlite3').read_bytes()
    # The frozen gallery also associates this session with participant deletion.
    store.delete('P001')
    assert client.get(f'/api/experiments/{session}/frames').status_code == 404


def test_unknown_quality_and_pipeline_failure_are_retained(tmp_path):
    engine,store,app,client = client_fixture(tmp_path)
    store.enroll('P001',vector(1),True)
    session = start(client)
    unknown = client.post('/api/image',content=jpeg(),headers={'Content-Type':'image/jpeg'}).json()['faces'][0]
    assert unknown['status'] == 'unknown'
    original = engine.analyze
    def poor(image):
        values = original(image); values[0]['embedding'] = None
        values[0]['quality']['reasons'] = ['face_clipped']; return values
    engine.analyze = poor
    assert client.post('/api/image',content=jpeg(),headers={'Content-Type':'image/jpeg'}).json()['faces'][0]['quality']['reasons'] == ['face_clipped']
    def broken(image): raise RuntimeError('secret exception text')
    engine.analyze = broken
    response = client.post('/api/image',content=jpeg(),headers={'Content-Type':'image/jpeg'})
    assert response.status_code == 500 and 'secret exception' not in response.text
    events = store.experiments.events(session)
    assert len(events) == 3 and events[-1]['error_type'] == 'RuntimeError'
    assert all(event['assets'] for event in events)
    assert events[-1]['request_id'] == response.headers['x-request-id']
    log = (tmp_path/'logs'/'application.jsonl').read_text()
    assert 'RuntimeError' in log and 'secret exception text' not in log


def test_sampling_quota_and_disk_failure_are_visible_and_do_not_block_recognition(tmp_path,monkeypatch):
    engine,store,app,client = client_fixture(tmp_path)
    session = start(client)
    engine.analyze = lambda image: []
    for _ in range(3): assert client.post('/api/frame',content=jpeg(),headers={'Content-Type':'image/jpeg'}).status_code == 200
    assert store.experiments.get(session)['snapshots'] == 1
    monkeypatch.setattr(experiments,'MAX_FRAMES',3)
    assert client.post('/api/frame',content=jpeg(),headers={'Content-Type':'image/jpeg'}).status_code == 200
    assert store.experiments.active is None
    assert 'quota' in client.get('/api/status').json()['experiment']['warning']
    assert store.experiments.get(session)['status'] == 'storage_full'
    monkeypatch.setattr(experiments,'MAX_FRAMES',100)
    start(client)
    def full(*args): raise OSError('No space')
    monkeypatch.setattr(store.experiments,'_asset',full)
    assert client.post('/api/image',content=jpeg(),headers={'Content-Type':'image/jpeg'}).status_code == 200
    assert 'incomplete' in client.get('/api/status').json()['experiment']['warning']


@pytest.mark.parametrize('damage',['asset','event','truncate','index','orphan'])
def test_integrity_rejects_tamper_missing_events_and_orphans(tmp_path,damage):
    _,store,_,client = client_fixture(tmp_path)
    session = start(client)
    response = client.post('/api/image',content=jpeg(),headers={'Content-Type':'image/jpeg'}).json()
    frame = response['recorded_evidence']['frame_id']
    client.post('/api/experiments/stop')
    if damage == 'asset':
        (tmp_path/'experiments'/session/f'{frame}-original.enc').write_bytes(b'corrupt')
    elif damage == 'orphan':
        (tmp_path/'experiments'/session/'orphan.enc').write_bytes(b'crash remainder')
    else:
        with store.experiments.db() as db:
            if damage == 'event': db.execute('UPDATE events SET chain=? WHERE session=?',('0'*64,session))
            elif damage == 'index': db.execute('DELETE FROM frame_index WHERE session=?',(session,))
            else: db.execute('DELETE FROM events WHERE session=?',(session,))
    assert client.post(f'/api/experiments/{session}/verify').status_code == 409
    assert client.get(f'/api/experiments/{session}/export').status_code == 409


def test_recording_restart_is_marked_interrupted_and_permissions_required(tmp_path):
    _,store,_,client = client_fixture(tmp_path)
    assert client.post('/api/experiments/start',json={'label':'test','consent':False}).status_code == 422
    assert client.post('/api/experiments/start',json={'label':'test','consent':True,'participants':['name']}).status_code == 422
    session = start(client)
    client.post('/api/image',content=jpeg(),headers={'Content-Type':'image/jpeg'})
    reopened = Store(tmp_path,store.model_id)
    assert reopened.experiments.get(session)['status'] == 'interrupted'
    assert reopened.experiments.verify(session)['verified']
    assert client.get('/api/diagnostics',headers={'X-Research-Token':'wrong'}).status_code == 401
    assert client.get(f'/api/experiments/{session}/frames',headers={'X-Research-Token':'wrong'}).status_code == 401
    assert client.get('/api/diagnostics',headers={'Origin':'https://other.example'}).status_code == 403


def test_recording_freezes_enrollment_and_view_additions(tmp_path):
    _,store,_,client = client_fixture(tmp_path)
    store.enroll('P001',vector(),True)
    start(client)
    client.post('/api/image',content=jpeg(),headers={'Content-Type':'image/jpeg'})
    for body in [{'participant':'P002','consent':True}, {'participant':'P001','consent':True,'mode':'add_view','view_label':'left'}]:
        result = client.post('/api/enroll',json=body)
        assert result.status_code == 409 and 'frozen gallery' in result.text
    assert len(store.views(store.records['P001'])) == 1


def test_ledger_read_failure_stops_recording_without_breaking_pipeline(tmp_path,monkeypatch):
    _,store,_,client = client_fixture(tmp_path)
    start(client)
    def failure(*args): raise OSError('ledger unreadable')
    monkeypatch.setattr(store.experiments,'get',failure)
    response = client.post('/api/image',content=jpeg(),headers={'Content-Type':'image/jpeg'})
    assert response.status_code == 200 and response.json()['recorded_evidence'] is None
    assert store.experiments.active is None and 'incomplete' in store.experiments.warning


def test_operational_logging_rotates_excludes_private_fields_and_reports_failure(tmp_path,monkeypatch):
    logs = OperationalLog(tmp_path,'test',max_bytes=500,backups=2)
    for _ in range(20): logs.emit('test',request_id='valid',token='secret',participant='P001',embedding=[1],notes='private')
    paths = list((tmp_path/'logs').glob('application.jsonl*'))
    assert len(paths) == 3
    text = ''.join(path.read_text() for path in paths)
    assert 'valid' in text and all(value not in text for value in ['secret','P001','embedding','private'])
    def fail(record): raise OSError('disk full')
    monkeypatch.setattr(logs.handler,'emit',fail)
    assert not logs.emit('failed') and not logs.health()['healthy']
    logs.close()


def test_startup_failure_is_logged_without_sensitive_exception_message(tmp_path,monkeypatch):
    import sys
    from face_research import cli, vision
    def failure(*args): raise ValueError('private startup detail')
    monkeypatch.setattr(vision,'OpenCVEngine',failure)
    monkeypatch.setattr(sys,'argv',['face-research','serve','--data',str(tmp_path)])
    with pytest.raises(ValueError): cli.main()
    text = (tmp_path/'logs'/'application.jsonl').read_text()
    assert 'startup_failure' in text and 'ValueError' in text
    assert 'private startup detail' not in text
