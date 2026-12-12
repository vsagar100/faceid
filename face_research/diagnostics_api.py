"""Authorized access to encrypted test captures, manifests and operational diagnostics."""
import hashlib
import io
import re
import zipfile
from fastapi import HTTPException
from fastapi.responses import Response
from .experiments import encoded
from cryptography.fernet import InvalidToken


def summary(item):
    return {key:value for key,value in item.items() if key != 'config'}


def install_routes(app, session, store, operations):
    from .app import RecordedTest

    @app.get('/api/diagnostics')
    def diagnostics():
        return {'logging': operations.health(), 'recent_logs': operations.recent(),
                'experiment': {**store.experiments.state(), 'active': summary(store.experiments.get(store.experiments.active)) if store.experiments.active else None},
                'sessions': [summary(item) for item in store.experiments.sessions()]}

    @app.get('/api/diagnostics/logs')
    def logs():
        stream = io.BytesIO()
        with zipfile.ZipFile(stream,'w',zipfile.ZIP_DEFLATED) as archive:
            for path in operations.directory.glob('application.jsonl*'):
                if path.is_file():
                    archive.writestr(path.name, path.read_bytes())
        store.audit({'type': 'operational_logs_export'})
        return Response(stream.getvalue(), media_type='application/zip',
                        headers={'Content-Disposition':'attachment; filename="faceid-application-logs.zip"'})

    @app.post('/api/experiments/start')
    def start(body: RecordedTest):
        if not body.consent or any(not re.fullmatch(r'P[0-9]{3,8}', value) for value in body.participants):
            raise HTTPException(422, 'Acknowledge recording consent and use pseudonymous participant IDs.')
        with session.lock:
            snapshot = {key: store.views(value) for key,value in store.records.items()}
            config = {**session.config, 'gallery_version': store.gallery_version,
                      'gallery_snapshot': snapshot, 'gallery_snapshot_sha256': hashlib.sha256(encoded(snapshot)).hexdigest()}
            try:
                item = store.experiments.start(body.model_dump(), config)
            except ValueError as error:
                raise HTTPException(409, str(error)) from error
            store.audit({'type':'recorded_test_start','test':item['id']})
            operations.emit('recorded_test_start',session_id=item['id'])
            return summary(item)

    @app.post('/api/experiments/stop')
    def stop():
        with session.lock:
            item = store.experiments.stop()
            if item:
                store.audit({'type':'recorded_test_stop','test':item['id']})
                operations.emit('recorded_test_stop',session_id=item['id'],frames=item['frames'])
            return summary(item) if item else {'stopped':True}

    def failure(error):
        if isinstance(error, KeyError):
            raise HTTPException(404,'Recorded evidence was not found.') from error
        operations.emit('evidence_access_error','ERROR',error=error)
        raise HTTPException(409,str(error) if isinstance(error,ValueError) else 'Recorded evidence cannot be verified or read. Consult Diagnostics.') from error

    @app.get('/api/experiments/{session_id}/frames')
    def frames(session_id: str, page: int = 1):
        if page < 1:
            raise HTTPException(422,'Page must be positive')
        try:
            item = store.experiments.get(session_id)
            total, sampled = store.experiments.sampled(session_id,page)
            config = {key:value for key,value in item['config'].items() if key != 'gallery_snapshot'}
            return {'session':summary(item),'config':config,'frames':sampled,
                    'page':page,'total_snapshots':total,'page_size':12}
        except (KeyError,ValueError,OSError,InvalidToken) as error:
            failure(error)

    @app.get('/api/experiments/{session_id}/frames/{frame_id}/{kind}')
    def image(session_id: str, frame_id: str, kind: str):
        try:
            value = store.experiments.asset(session_id,frame_id,kind)
            store.audit({'type':'recorded_image_view','test':session_id,'frame':frame_id,'kind':kind})
            return Response(value,media_type='image/jpeg')
        except (KeyError,ValueError,OSError,InvalidToken) as error:
            failure(error)

    @app.post('/api/experiments/{session_id}/verify')
    def verify(session_id: str):
        try:
            return store.experiments.verify(session_id)
        except (KeyError,ValueError,OSError,InvalidToken) as error:
            failure(error)

    @app.get('/api/experiments/{session_id}/export')
    def export(session_id: str):
        try:
            data = store.experiments.export(session_id)
            store.audit({'type':'recorded_test_export','test':session_id})
            return Response(data,media_type='application/zip',headers={'Content-Disposition':f'attachment; filename="faceid-test-{session_id}.zip"'})
        except (KeyError,ValueError,OSError,InvalidToken) as error:
            failure(error)

    @app.delete('/api/experiments/{session_id}')
    def delete(session_id: str):
        try:
            with session.lock:
                store.experiments.delete(session_id)
                store.audit({'type':'recorded_test_delete','test':session_id})
            return {'deleted':session_id}
        except (KeyError,ValueError,OSError,InvalidToken) as error:
            failure(error)
