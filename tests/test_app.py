import time
import cv2
import numpy as np
from fastapi.testclient import TestClient
from face_research.app import create_app
from face_research.storage import Store
from face_research.vision import decode_jpeg
import pytest


class FakeEngine:
    model_id="fake-test-only"
    def __init__(self): self.usable=True; self.visible=True
    def analyze(self,image):
        if not self.visible: return []
        vector=np.zeros(128);vector[0]=1
        return [{"box":[10,10,90,90],"embedding":vector if self.usable else None,
                 "quality":{"reasons":[] if self.usable else ["blur"]}}]


def jpeg():
    return cv2.imencode('.jpg',np.full((120,160,3),128,dtype=np.uint8))[1].tobytes()


def fixture(tmp_path):
    engine=FakeEngine();store=Store(tmp_path,engine.model_id)
    app=create_app(engine,store,"test-key")
    client=TestClient(app,base_url="http://127.0.0.1",headers={"X-Research-Token":"test-key"})
    return engine,store,app,client


def frame(client):
    response=client.post('/api/frame',content=jpeg(),headers={"Content-Type":"image/jpeg"})
    assert response.status_code==200,response.text
    return response.json()


def test_auth_origin_and_frame_bounds(tmp_path):
    _,_,_,client=fixture(tmp_path)
    assert client.get('/api/status',headers={"X-Research-Token":"wrong"}).status_code==401
    assert client.get('/api/status',headers={"Origin":"https://external.example"}).status_code==403
    assert client.post('/api/frame',content=b'x'*2_000_001,headers={"Content-Type":"image/jpeg"}).status_code==413
    assert client.post('/api/frame',content=b'not jpeg',headers={"Content-Type":"image/jpeg"}).status_code==400
    assert client.get('/').headers['cache-control']=='no-store'


def test_enrollment_candidate_review_and_deletion(tmp_path):
    _,store,app,client=fixture(tmp_path)
    with client:
        assert client.post('/api/enroll',json={"participant":"P001","consent":True}).status_code==409
        for _ in range(3): frame(client)
        assert client.post('/api/enroll',json={"participant":"P001","consent":False}).status_code==409
        assert client.post('/api/enroll',json={"participant":"P001","consent":True}).status_code==200
        for _ in range(3): result=frame(client)
        assert result['faces'][0]['status']=='candidate'
        assert len(result['pending'])==1
        event=result['pending'][0]['id']
        assert client.post(f'/api/review/{event}',json={"action":"uncertain"}).json()['result']=='uncertain'
        assert client.post(f'/api/review/{event}',json={"action":"confirm"}).status_code==404
        assert frame(client)['pending']==[]  # No repeated alert per temporary track.
        assert client.delete('/api/participants/P001').status_code==200
        assert store.gallery()=={} and app.state.session.latest==[]


def test_poor_current_frame_does_not_reuse_old_evidence(tmp_path):
    engine,store,_,client=fixture(tmp_path)
    vector=np.zeros(128);vector[0]=1;store.enroll('P001',vector,True)
    for _ in range(3): frame(client)
    engine.usable=False
    result=frame(client)
    assert result['faces'][0]['status']=='insufficient_evidence'
    assert client.post('/api/enroll',json={"participant":"P002","consent":True}).status_code==409


def test_expired_review_and_stale_enrollment_refused(tmp_path):
    _,store,app,client=fixture(tmp_path)
    vector=np.zeros(128);vector[0]=1;store.enroll('P001',vector,True)
    for _ in range(3): result=frame(client)
    event=result['pending'][0]['id']
    app.state.session.pending[event]['created']=time.monotonic()-121
    assert client.post(f'/api/review/{event}',json={"action":"confirm"}).status_code==404
    app.state.session.latest_at=time.monotonic()-4
    assert client.post('/api/enroll',json={"participant":"P002","consent":True}).status_code==409


def test_rejects_oversized_jpeg_before_decode():
    image=bytearray(jpeg())
    marker=image.find(b'\xff\xc0'); assert marker>0
    image[marker+5:marker+7]=(10000).to_bytes(2,'big')
    with pytest.raises(ValueError,match='1280'): decode_jpeg(bytes(image))

