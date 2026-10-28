"""Run with python -m writer3.material_server --data-dir ./素材库数据."""
from __future__ import annotations

import argparse
import base64
import binascii
import hmac
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from .material_library import MaterialLibrary
from .trajectory import MAX_SOURCE_BYTES, svg_bytes

MAX_REQUEST_BYTES = ((MAX_SOURCE_BYTES + 2) // 3) * 4 + 100_000


class MaterialHandler(BaseHTTPRequestHandler):
    server_version = 'CPBotMaterial/1'

    def send(self, status, value, content_type='application/json; charset=utf-8', filename=None):
        data = json.dumps(value, ensure_ascii=False).encode('utf-8') if not isinstance(value, bytes) else value
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cache-Control', 'no-store')
        if filename:
            self.send_header('Content-Disposition', "attachment; filename*=UTF-8''" + quote(filename, safe=''))
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        if self.headers.get_content_type() != 'application/json':
            raise ValueError('请求须使用 application/json')
        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            raise ValueError('请求长度无效') from None
        if not 0 < length <= MAX_REQUEST_BYTES:
            raise ValueError('请求为空或超过上传大小限制（原文件最多20MB）')
        try:
            value = json.loads(self.rfile.read(length))
        except (ValueError, UnicodeError):
            raise ValueError('请求 JSON 格式错误') from None
        if not isinstance(value, dict):
            raise ValueError('请求须为 JSON 对象')
        return value

    def handle_request(self):
        route = urlsplit(self.path)
        if self.command == 'GET' and route.path == '/':
            page = Path(__file__).with_name('material_library.html').read_bytes()
            required = b'true' if self.server.library_token else b'false'
            return self.send(200, page.replace(b'__TOKEN_REQUIRED__', required), 'text/html; charset=utf-8')
        if not route.path.startswith('/api/'):
            return self.send(404, {'error': '接口不存在'})
        token = self.server.library_token
        if token and not hmac.compare_digest(self.headers.get('Authorization', '').encode(), ('Bearer ' + token).encode()):
            return self.send(401, {'error': '请填写有效的素材库访问令牌'})
        library = self.server.library
        parts = route.path.strip('/').split('/')
        if parts == ['api', 'materials']:
            if self.command == 'GET':
                query = parse_qs(route.query)
                return self.send(200, library.search(query.get('query', [''])[0], query.get('category', [''])[0]))
            if self.command == 'POST':
                value = self.body()
                try:
                    encoded = value.get('data_base64', '')
                    if not isinstance(encoded, str):
                        raise ValueError('素材数据须为 Base64 文本')
                    data = base64.b64decode(encoded, validate=True)
                except (binascii.Error, ValueError):
                    raise ValueError('素材数据不是有效的 Base64') from None
                return self.send(201, library.create(value, value.get('filename'), data, value.get('options')))
        if len(parts) in (3, 4) and parts[:2] == ['api', 'materials']:
            identifier = parts[2]
            if len(parts) == 3:
                if self.command == 'GET':
                    return self.send(200, library.get(identifier))
                if self.command == 'PATCH':
                    return self.send(200, library.update(identifier, self.body()))
                if self.command == 'DELETE':
                    library.delete(identifier)
                    return self.send(200, {'deleted': identifier})
            if self.command == 'GET' and len(parts) == 4:
                if parts[3] == 'source':
                    filename, data = library.source(identifier)
                    return self.send(200, data, 'application/octet-stream', filename)
                value = library.get(identifier)
                if parts[3] == 'trajectory':
                    return self.send(200, value['trajectory'], filename=value['name'] + '.trajectory.json')
                if parts[3] == 'preview.svg':
                    return self.send(200, svg_bytes(value['trajectory']['scene']), 'image/svg+xml; charset=utf-8')
        return self.send(404, {'error': '接口不存在'})

    def dispatch(self):
        try:
            self.handle_request()
        except KeyError:
            self.send(404, {'error': '素材不存在'})
        except (ValueError, TypeError) as exc:
            self.send(400, {'error': str(exc)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            self.log_error('material request failed')
            self.send(500, {'error': '素材库处理失败，请检查服务器日志和存储空间'})

    do_GET = do_POST = do_PATCH = do_DELETE = dispatch


def make_server(host, port, database, token=''):
    if host not in ('127.0.0.1', 'localhost', '::1') and not token:
        raise ValueError('对外监听须设置 CP_BOT_LIBRARY_TOKEN')
    server = ThreadingHTTPServer((host, port), MaterialHandler)
    server.library = MaterialLibrary(database)
    server.library_token = token
    return server


def main():
    parser = argparse.ArgumentParser(description='CP_bot 诗词意象素材库')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--data-dir', type=Path, default=Path('素材库数据'))
    args = parser.parse_args()
    try:
        server = make_server(args.host, args.port, args.data_dir / 'materials.sqlite3',
                             os.environ.get('CP_BOT_LIBRARY_TOKEN', ''))
    except ValueError as exc:
        parser.error(str(exc))
    print(f'素材库已启动：http://{args.host}:{server.server_port} （Ctrl+C 停止）', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
