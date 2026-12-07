"""E8-31: fixed-loopback, read-only UI transport and contract validation."""
from __future__ import annotations

import json
import os
from datetime import date, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

from pydantic import ValidationError

from recon.output import FreshnessFile, StatusFile
from ui.calendar import choose_day

BASE_URL = 'http://127.0.0.1:8000'
RUNNER_LABELS = {'pipeline': 'pipeline · 엔진', 'baseline': 'baseline · 체크박스 기준선'}


class ApiClientError(ValueError):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _opener():
    # Environment proxy settings and redirects must never send local results elsewhere.
    return build_opener(ProxyHandler({}), _NoRedirect())


def api_url() -> str:
    """Server address is local operator configuration, never a request parameter."""
    try:
        value = os.environ.get('RECON_API_URL', BASE_URL)
        url = urlsplit(value)
        if (url.scheme != 'http' or url.hostname not in {'127.0.0.1', 'localhost', '::1'}
                or url.username is not None or url.password is not None
                or url.path not in ('', '/') or url.query or url.fragment
                or (url.port is not None and not 1 <= url.port <= 65535)):
            return BASE_URL
        return f'{url.scheme}://{url.netloc}'
    except (ValueError, TypeError):
        return BASE_URL


def _timeout_error():
    return ApiClientError('API 응답 대기 시간이 초과되었습니다. 첫 요청은 기간 전체 판정으로 오래 걸릴 수 있습니다. '
                          '잠시 뒤 다시 시도하거나 파일 모드로 바꿔 볼 수 있습니다.')


def _get(endpoint: str, **params):
    query = urlencode({k: v.isoformat() if isinstance(v, date) else v
                       for k, v in params.items() if v is not None})
    url = api_url() + '/api/' + endpoint + ('?' + query if query else '')
    try:
        with _opener().open(url, timeout=120) as response:
            return json.loads(response.read().decode('utf-8'))
    except TimeoutError:
        raise _timeout_error() from None
    except HTTPError as error:
        try:
            payload = json.loads(error.read(65536).decode('utf-8'))
            detail = payload.get('detail') if isinstance(payload, dict) else None
        except (OSError, ValueError, UnicodeError):
            detail = None
        finally:
            error.close()
        reason = f": {detail}" if isinstance(detail, str) and detail else ''
        raise ApiClientError(f'API 응답 오류 ({error.code}){reason}') from None
    except URLError as error:
        if isinstance(error.reason, TimeoutError):
            raise _timeout_error() from None
        raise ApiClientError('API에 연결할 수 없습니다. 서버 실행과 포트를 확인하거나 파일 모드로 바꿔 볼 수 있습니다.') from None
    except Exception:
        raise ApiClientError('API에 연결하거나 결과를 읽을 수 없습니다. 파일 모드로 바꿔 볼 수 있습니다.') from None


def _model(model, value):
    try:
        return model.model_validate(value)
    except (ValidationError, ValueError, TypeError):
        raise ApiClientError('API 결과가 출력 계약과 맞지 않습니다. 파일 모드로 바꿔 볼 수 있습니다.') from None


def get_status(runner='pipeline', day=None) -> StatusFile:
    return _model(StatusFile, _get('status', runner=runner, date=day))


def get_freshness(runner='pipeline', day=None) -> FreshnessFile:
    return _model(FreshnessFile, _get('freshness', runner=runner, date=day))


def get_runners() -> list[dict]:
    value = _get('runners')
    try:
        if not isinstance(value, list) or not value:
            raise ValueError
        for runner in value:
            if not isinstance(runner['name'], str) or type(runner['available']) is not bool:
                raise ValueError
            if runner['dates']:
                date.fromisoformat(runner['from'])
                date.fromisoformat(runner['to'])
            if type(runner.get('supports_freshness', True)) is not bool:
                raise ValueError
            for day in runner['dates'] + runner['snapshot_dates']:
                date.fromisoformat(day)
        return value
    except (KeyError, ValueError, TypeError):
        raise ApiClientError('API 판정기 목록을 읽을 수 없습니다. 파일 모드로 바꿔 볼 수 있습니다.') from None


def select_source(widget) -> str:
    return widget.radio('데이터 출처', ('API', '파일'), index=0, key='data_source')


def source_label(mode: str) -> str:
    return 'API 결과' if mode == 'API' else '파일 결과'


def choose_request(widget, *, freshness=False):
    """Display only the server's runner/date choices; no engine logic in the UI."""
    widget.caption('첫 요청은 기간 전체를 판정하므로 시간이 걸릴 수 있습니다.')
    runners = get_runners()
    if freshness:
        runners = [r for r in runners if r.get('supports_freshness', True)]
    if not runners:
        raise ApiClientError('고를 수 있는 판정기가 없습니다.')
    names = [r['name'] for r in runners]
    name = widget.selectbox('판정기', names, key='api_runner',
                            format_func=lambda value: RUNNER_LABELS.get(value, value))
    info = next(r for r in runners if r['name'] == name)
    dates = info['snapshot_dates'] if freshness else info['dates']
    if not dates:
        raise ApiClientError('고를 수 있는 날짜가 없습니다. 새로고침 · 입력 생성 명령이 필요합니다. 파일 모드로 바꿔 볼 수 있습니다.')
    days = sorted({date.fromisoformat(d) for d in dates})
    if freshness:
        days = [days[0] + timedelta(days=offset) for offset in range((days[-1] - days[0]).days + 1)]
    day = choose_day(widget, days,
                     key='api_freshness_calendar' if freshness else 'api_status_calendar',
                     snapshots=[date.fromisoformat(d) for d in info['snapshot_dates']] if freshness else ())
    if freshness:
        widget.caption('기준 시각은 선택한 스냅샷의 실제 관측 시각입니다.')
    return info['name'], day
