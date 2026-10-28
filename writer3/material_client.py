"""Small HTTP client used by the desktop trajectory workspace."""
import base64
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


class MaterialClient:
    def __init__(self, base_url, token=''):
        parsed = urlsplit(base_url)
        if (parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password
                or parsed.query or parsed.fragment):
            raise ValueError('素材库地址须为 http(s)://主机:端口/可选前缀，不含用户名或密码')
        self.base_url = base_url.rstrip('/')
        self.token = token

    def request(self, path, method='GET', value=None):
        headers = {'Accept': 'application/json'}
        if self.token:
            headers['Authorization'] = 'Bearer ' + self.token
        data = None
        if value is not None:
            headers['Content-Type'] = 'application/json'
            data = json.dumps(value, ensure_ascii=False).encode('utf-8')
        request = Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with urlopen(request, timeout=60) as response:
                return json.load(response)
        except HTTPError as exc:
            with exc:
                try:
                    message = json.load(exc).get('error', f'HTTP {exc.code}')
                except (ValueError, AttributeError):
                    message = f'HTTP {exc.code}'
            raise ValueError(message) from None
        except (URLError, TimeoutError, OSError):
            raise ValueError('无法连接素材库，请检查地址、网络和服务状态') from None

    def search(self, query='', category=''):
        return self.request('/api/materials?' + urlencode({'query': query, 'category': category}))

    def get(self, identifier):
        return self.request('/api/materials/' + identifier)

    def upload(self, fields, filename, data, options=None):
        return self.request('/api/materials', 'POST', {
            **fields, 'filename': filename, 'data_base64': base64.b64encode(data).decode('ascii'),
            'options': options or {}})

    def update(self, identifier, fields):
        return self.request('/api/materials/' + identifier, 'PATCH', fields)

    def delete(self, identifier):
        return self.request('/api/materials/' + identifier, 'DELETE')
