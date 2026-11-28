import pytest
from fastapi.testclient import TestClient
from app import app

@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv('CATALOG_DB',str(tmp_path/'test.db'))
    with TestClient(app) as c:
        yield c

def add(c, price=100, category='books'):
    r=c.post('/products',json={'name':'Item','category':category,'price':price})
    assert r.status_code==201
    return r.json()

def test_crud(client):
    p=add(client); url=f"/products/{p['id']}"
    assert client.get(url).json()==p
    assert client.put(url,json={'name':'New','category':'other','price':200}).json()['price']==200
    assert client.delete(url).status_code==204
    assert client.get(url).status_code==404
    assert client.delete(url).status_code==404

def test_filters(client):
    a=add(client,100); b=add(client,200); add(client,201); add(client,100,'other')
    assert client.get('/products',params={'category':'books','min_price':100,'max_price':200}).json()['items']==[a,b]
    assert len(client.get('/products',params={'min_price':100,'max_price':100}).json()['items'])==2

def test_pagination(client):
    expected=[add(client,100) for _ in range(3)]+[add(client,200)]
    first=client.get('/products',params={'limit':2}).json()
    second=client.get('/products',params={'limit':2,'cursor':first['next_cursor']}).json()
    assert first['items']+second['items']==expected
    assert second['next_cursor'] is None
    assert client.get('/products',params={'cursor':first['next_cursor'],'category':'other'}).status_code==422

def test_validation(client):
    assert client.post('/products',json={'name':' ','category':'x','price':-1}).status_code==422
    assert client.get('/products?min_price=20&max_price=10').status_code==422
    assert client.get('/products?cursor=bad').status_code==422
