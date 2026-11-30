"""하루 한 번 실행하는 진입점. 백로그: E3-06 (이종은). 출력 계약: docs/07_output_contract.md.

리플레이(eval/replay.py, E5-01 박정현)와 실제 운영(예약 실행)이 같은 함수를 부른다.
①~⑥ 단계(docs/01_architecture.md 2절)는 이 함수 안에서만 엮는다.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from recon.collectors import Collector
from recon.models import Event, MappingResult
from recon.output import StatusFile

# mapper.map_message 와 같은 모양. 리플레이 · 테스트에서 가짜 매퍼로 바꿔 끼운다
Mapper = Callable[[Event, list[str], list[str]], MappingResult | None]


def run(collector: Collector, rules: dict, as_of: datetime, *,
        prev: StatusFile | None = None,
        mapper: Mapper | None = None) -> StatusFile:
    """as_of 기준으로 진행 중인 모든 케이스를 판정해 status.json 한 장을 돌려준다.

    - rules  : yaml.safe_load(rules/evidence_rules.yaml) 결과
    - prev   : 전날 결과. history · days_wrong 를 이어 쌓는 데 쓴다. None 이면 첫날
    - mapper : None 이면 LLM 을 부르지 않는다 (등급 A · H 만으로 판정)

    파일을 쓰지 않는다. 쓰기는 부르는 쪽이 recon.output.write_json(status_path(day)) 로 한다.
    """
    raise NotImplementedError("E3-06")
