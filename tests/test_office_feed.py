import hmac
import json
from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from routers import office_router


def client():
    app = FastAPI()
    app.include_router(office_router.router)
    return TestClient(app)


def test_office_feed_fails_closed_and_pages(monkeypatch):
    monkeypatch.delenv('VERCEL', raising=False)
    monkeypatch.delenv('GEREGE_SYNC_TOKEN', raising=False)
    assert client().get('/api/office/events').status_code == 401
    token = 'local-test-token-longer-than-24-characters'
    monkeypatch.setenv('GEREGE_SYNC_TOKEN', token)
    monkeypatch.setenv('VERCEL', '1')
    monkeypatch.delenv('DATABASE_URL', raising=False)
    assert client().get('/api/office/events', headers={'Authorization':'Bearer '+token}).status_code == 401
    monkeypatch.delenv('VERCEL', raising=False)
    assert client().get('/api/office/events', headers={'Authorization':'Bearer wrong'}).status_code == 401
    rows = [(5,json.dumps({'id':'office-test5','kind':'escalation','title':'Needs operator','summary':'Review in CRM'}))]
    connection = Mock()
    connection.execute.return_value.fetchall.return_value = rows
    monkeypatch.setattr(office_router.database, 'get_connection', lambda: connection)
    result = client().get('/api/office/events?cursor=4', headers={'Authorization':'Bearer '+token})
    assert result.status_code == 200
    assert result.json() == {'events':[{'id':'office-test5','kind':'escalation','title':'Needs operator',
                                       'summary':'Review in CRM'}], 'next_cursor':'5'}
    assert connection.execute.call_args.args[1] == (4,)
    assert client().get('/api/office/events?cursor=bad',headers={'Authorization':'Bearer '+token}).status_code == 400


def test_relay_signs_exact_body_and_is_optional(monkeypatch):
    event={'id':'office-5','kind':'error','title':'Request failed','summary':''}
    monkeypatch.delenv('GEREGE_WEBHOOK_SECRET',raising=False)
    assert office_router.relay_office_event(event) is False
    secret='local-test-webhook-secret-longer-than-24'
    monkeypatch.setenv('GEREGE_WEBHOOK_SECRET',secret)
    monkeypatch.setenv('GEREGE_OFFICE_RELAY_URL','https://relay.example.test/office')
    reply=Mock(status_code=200)
    transport=Mock()
    transport.__enter__=Mock(return_value=transport)
    transport.__exit__=Mock(return_value=False)
    transport.post.return_value=reply
    monkeypatch.setattr(office_router.httpx,'Client',lambda **kwargs:transport)
    assert office_router.relay_office_event(event) is True
    body=transport.post.call_args.kwargs['content']
    headers=transport.post.call_args.kwargs['headers']
    expected='sha256='+hmac.digest(secret.encode(),headers['X-Gerege-Timestamp'].encode()+b'\n'+body,'sha256').hex()
    assert hmac.compare_digest(headers['X-Gerege-Signature'],expected)
