"""E8-21: 수집된 Notion 스냅샷으로 최신화 결과를 만든다."""
from __future__ import annotations

import argparse
import logging
from collections.abc import Sequence
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT))

from recon.collectors import MockCollector
from recon.drafter import AnthropicDraftClient, CachedClient, Drafter
from recon.notion_live import LiveRunError, run_live
from recon.reflection import DEFAULT_DECISIONS


_LOG = logging.getLogger(__name__)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Notion 관측 → 자료 최신화 결과')
    parser.add_argument('--snapshots', type=Path, default=ROOT / 'out/notion/snapshots')
    parser.add_argument('--runs', type=Path, default=ROOT / 'out/notion/runs')
    parser.add_argument('--mock', type=Path, required=True)
    parser.add_argument('--decisions', type=Path)
    parser.add_argument('--drafter', choices=('none', 'cached', 'anthropic'), default='cached')
    args = parser.parse_args(argv)
    try:
        collector = MockCollector(args.mock)
        rules = yaml.safe_load((ROOT / 'rules/evidence_rules.yaml').read_text(encoding='utf-8'))
        drafter = None
        if args.drafter != 'none':
            inner = AnthropicDraftClient() if args.drafter == 'anthropic' else None
            drafter = Drafter(CachedClient(inner, args.mock / 'llm_cache'))
        result = run_live(args.snapshots, args.runs, collector, rules, drafter,
                          args.decisions if args.decisions is not None
                          else args.mock / DEFAULT_DECISIONS.name,
                          rules_version=f"evidence_rules v{rules['version']} · template {rules['template']}")
    except LiveRunError as error:
        print(str(error), file=sys.stderr)
        return 1
    except Exception as error:
        _LOG.debug('%s', type(error).__name__)
        print('live_run_failed', file=sys.stderr)
        return 1
    if result is not None:
        print(f'freshness: {result}')
    else:
        print('freshness: no_result')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
