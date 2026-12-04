"""E8-31: loopback-only REST entrypoint: python -m recon.api."""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from recon.api_engine import ApiEngine, ApiError, log_failure
from recon.output import FreshnessFile, StatusFile


def create_app(engine: ApiEngine | None = None) -> FastAPI:
    engine = engine if engine is not None else ApiEngine()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(ApiError)
    async def api_error(request: Request, error: ApiError):
        return JSONResponse(status_code=error.status_code, content={'detail': error.detail})

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError):
        return JSONResponse(status_code=400, content={'detail': '잘못된 요청 인자'})

    @app.middleware('http')
    async def safe_errors(request: Request, call_next):
        hosts = request.headers.getlist('host')
        match = re.fullmatch(r'(?:127\.0\.0\.1|localhost|\[::1\])(?::([0-9]{1,5}))?',
                             hosts[0].lower()) if len(hosts) == 1 else None
        if match is None or (match[1] is not None and not 1 <= int(match[1]) <= 65535):
            return JSONResponse(status_code=400, content={'detail': '허용되지 않은 Host'})
        allowed = {'/api/health': set(), '/api/runners': set(), '/api/status': {'runner', 'date'},
                   '/api/freshness': {'runner', 'date'}, '/api/compare': {'date'}}
        keys = list(request.query_params.keys())
        if request.url.path in allowed and (set(keys) - allowed[request.url.path]
                or any(len(request.query_params.getlist(k)) != 1 for k in keys)):
            return JSONResponse(status_code=400, content={'detail': '잘못된 요청 인자'})
        try:
            return await call_next(request)
        except Exception as error:
            stage = {'/api/status': 'status', '/api/freshness': 'freshness', '/api/compare': 'compare',
                     '/api/health': 'health', '/api/runners': 'runners'}.get(request.url.path, 'request')
            log_failure(error, request.query_params.get('runner', 'pipeline'), stage)
            return JSONResponse(status_code=500, content={'detail': '판정 실패'})

    @app.get('/api/health')
    def health():
        return engine.health()

    @app.get('/api/runners')
    def runners():
        return engine.runners()

    @app.get('/api/status', response_model=StatusFile)
    def status(runner: str = 'pipeline', date: str | None = None):
        return engine.status(runner, date)

    @app.get('/api/freshness', response_model=FreshnessFile)
    def freshness(runner: str = 'pipeline', date: str | None = None):
        return engine.freshness(runner, date)

    @app.get('/api/compare', response_model=dict[str, StatusFile])
    def compare(date: str | None = None):
        return {name: engine.status(name, date) for name in ('pipeline', 'normal')}

    return app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='로컬 판정 API (루프백 전용)')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--data-root', type=Path)
    parser.add_argument('--out-root', type=Path)
    args = parser.parse_args(argv)
    if args.host not in {'127.0.0.1', 'localhost', '::1'} or not 1 <= args.port <= 65535:
        print('루프백 호스트와 유효한 포트만 허용합니다', file=sys.stderr)
        return 1
    import uvicorn
    app = create_app(ApiEngine(data_root=args.data_root, out_root=args.out_root))
    uvicorn.run(app, host=args.host, port=args.port, access_log=False)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
