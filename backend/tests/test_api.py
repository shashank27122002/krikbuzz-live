from fastapi.testclient import TestClient
from app.main import app
from app.database import Base, engine

client = TestClient(app)

def test_health():
    assert client.get('/api/health').json() == {'status': 'ok'}

def test_demo_match_exists():
    matches = client.get('/api/matches').json()
    assert any(m['id'] == 'demo' for m in matches)

def test_signup_login_and_score():
    import uuid
    email = f"fan-{uuid.uuid4().hex[:8]}@example.com"
    created = client.post('/api/auth/signup', json={'email': email, 'password': 'secure-pass-123', 'name': 'Test Fan'})
    assert created.status_code == 200
    assert created.json()['user']['role'] == 'fan'
    login = client.post('/api/auth/login', json={'email': email, 'password': 'secure-pass-123'})
    assert login.status_code == 200
    token = login.json()['token']
    score = client.get('/api/matches/demo/score', headers={'Authorization': f'Bearer {token}'})
    assert score.status_code == 200
    assert {'runs', 'wickets', 'overs', 'runRate'} <= score.json().keys()

def test_fan_cannot_simulate():
    import uuid
    email = f"fan-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post('/api/auth/signup', json={'email': email, 'password': 'secure-pass-123', 'name': 'Fan'})
    token = r.json()['token']
    denied = client.post('/api/matches/demo/simulate', headers={'Authorization': f'Bearer {token}'})
    assert denied.status_code == 403
