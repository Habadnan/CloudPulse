"""Real enrollment for API tests; never disables authorization."""
import secrets
from fastapi.testclient import TestClient

OPERATOR_TOKEN = secrets.token_urlsafe(32)


def enroll(app, location='home', name='Test agent'):
    with TestClient(app, headers={'X-CloudPulse':'agent', 'Authorization':'Bearer '+OPERATOR_TOKEN}) as admin:
        invitation = admin.post('/api/v1/enrollments', json={'name':name, 'location':location})
        assert invitation.status_code == 201, invitation.text
        result = admin.post('/api/v1/enroll', json={'enrollment_token':invitation.json()['enrollment_token']})
        assert result.status_code == 201, result.text
        return result.json()


def headers(credentials):
    return {'X-CloudPulse':'agent', 'Authorization':'Bearer '+credentials['token']}
