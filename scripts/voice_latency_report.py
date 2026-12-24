#!/usr/bin/env python
"""Lê linhas ``[VOICE-LATENCY]`` e calcula p50/p95 por etapa (Fase 0).

O servidor grava, com ``JARVIS_VOICE_LATENCY_LOG=true``, uma linha por turno em
``logs/jarvis.log`` (ou no diretório de ``JARVIS_LOG_DIR``):

    [VOICE-LATENCY] stt=420ms llm_ttft=610ms llm_total=2100ms tts=380ms total=2500ms

O navegador grava, com ``VITE_JARVIS_LATENCY_LOG=1``, o TTFA no console:

    [VOICE-LATENCY] ttfa=1234ms

O script aceita um ou mais arquivos (log do servidor, console copiado do
navegador ou os dois) e mostra N, p50 e p95 de cada etapa. O resumo pode ser
salvo em ``data/voice-latency/<nome>.json`` e comparado com outra coleta.

Uso:
    python scripts/voice_latency_report.py logs/jarvis.log ttfa-antes.txt --last 5 --label antes --save antes
    python scripts/voice_latency_report.py logs/jarvis.log ttfa-depois.txt --last 5 --label depois --compare antes
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LOG = ROOT / "logs" / "jarvis.log"
SNAPSHOT_DIR = ROOT / "data" / "voice-latency"
MARKER = "[VOICE-LATENCY]"
STAGES: tuple[str, ...] = (
    "stt",
    "llm_ttft",
    "llm_total",
    "tts",
    "total",
    "ttfa",
)
_PAIR_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=(-?\d+(?:\.\d+)?)ms\b")


def parse_lines(text: str) -> tuple[list[dict[str, float]], list[float]]:
    """Extrai turnos do servidor e valores de TTFA do texto recebido."""
    turns: list[dict[str, float]] = []
    ttfa: list[float] = []
    for line in text.splitlines():
        if MARKER not in line:
            continue
        values: dict[str, float] = {}
        for name, raw in _PAIR_RE.findall(line.split(MARKER, 1)[1]):
            if name in STAGES:
                values[name] = float(raw)
        if "ttfa" in values:
            ttfa.append(values.pop("ttfa"))
        if values:
            turns.append(values)
    return turns, ttfa


def percentile(values: list[float], pct: float) -> float:
    """Percentil com interpolação linear (mesmo método do numpy)."""
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * pct / 100.0
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def summarize(
    turns: list[dict[str, float]], ttfa: list[float]
) -> dict[str, dict[str, float | int]]:
    """Resumo por etapa: quantidade, p50 e p95."""
    by_stage: dict[str, list[float]] = {stage: [] for stage in STAGES}
    for turn in turns:
        for stage, value in turn.items():
            if stage in by_stage:
                by_stage[stage].append(value)
    by_stage["ttfa"].extend(ttfa)

    result: dict[str, dict[str, float | int]] = {}
    for stage in STAGES:
        values = by_stage[stage]
        if values:
            result[stage] = {
                "n": len(values),
                "p50": round(percentile(values, 50), 1),
                "p95": round(percentile(values, 95), 1),
            }
    return result


def _read_inputs(paths: list[Path]) -> str:
    return "\n".join(
        path.read_text(encoding="utf-8-sig", errors="replace") for path in paths
    )


def _format_ms(value: float | None) -> str:
    return "-" if value is None else f"{value:.0f}"


def _print_table(
    headers: list[str], rows: list[list[str]], *, markdown: bool
) -> None:
    if markdown:
        print("| " + " | ".join(headers) + " |")
        print("| " + " | ".join("---" for _ in headers) + " |")
        for row in rows:
            print("| " + " | ".join(row) + " |")
        return
    widths = [len(header) for header in headers]
    for row in rows:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], len(cell))
    print("  ".join(header.ljust(widths[i]) for i, header in enumerate(headers)))
    print("  ".join("-" * width for width in widths))
    for row in rows:
        print("  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)))


def _print_summary(
    summary: dict[str, dict[str, float | int]], *, markdown: bool
) -> None:
    rows = [
        [stage, str(stats["n"]), _format_ms(stats["p50"]), _format_ms(stats["p95"])]
        for stage, stats in summary.items()
    ]
    _print_table(["Etapa", "N", "p50", "p95"], rows, markdown=markdown)


def _print_comparison(
    before_label: str,
    before: dict[str, dict[str, float | int]],
    after_label: str,
    after: dict[str, dict[str, float | int]],
    *,
    markdown: bool,
) -> None:
    rows: list[list[str]] = []
    for stage in STAGES:
        if stage not in before and stage not in after:
            continue
        old = before.get(stage)
        new = after.get(stage)
        old_p50 = old["p50"] if old else None
        new_p50 = new["p50"] if new else None
        old_p95 = old["p95"] if old else None
        new_p95 = new["p95"] if new else None
        diff_p50 = (
            new_p50 - old_p50
            if old_p50 is not None and new_p50 is not None
            else None
        )
        diff_p95 = (
            new_p95 - old_p95
            if old_p95 is not None and new_p95 is not None
            else None
        )
        rows.append(
            [
                stage,
                _format_ms(old_p50),
                _format_ms(new_p50),
                "-" if diff_p50 is None else f"{diff_p50:+.0f}",
                _format_ms(old_p95),
                _format_ms(new_p95),
                "-" if diff_p95 is None else f"{diff_p95:+.0f}",
            ]
        )
    print()
    print(
        f"Comparacao: {before_label} -> {after_label} "
        "(dif = depois - antes; negativo = mais rapido):"
    )
    _print_table(
        [
            "Etapa",
            "p50 antes",
            "p50 depois",
            "dif p50",
            "p95 antes",
            "p95 depois",
            "dif p95",
        ],
        rows,
        markdown=markdown,
    )


def _snapshot_path(value: str) -> Path:
    """Resolve nome curto em data/voice-latency; caminho com separador é literal."""
    if "/" in value or "\\" in value:
        return Path(value)
    name = value[:-5] if value.lower().endswith(".json") else value
    if not name:
        raise ValueError("nome de snapshot vazio")
    return SNAPSHOT_DIR / f"{name}.json"


def _save_snapshot(
    path: Path, label: str, summary: dict[str, dict[str, float | int]]
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "label": label,
        "saved_at": datetime.now().isoformat(timespec="seconds"),
        "summary": summary,
    }
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return path


def _load_snapshot(
    path: Path,
) -> tuple[str, dict[str, dict[str, float | int]]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    summary = data.get("summary")
    if not isinstance(summary, dict):
        raise ValueError("snapshot sem a chave 'summary'")
    for stage, stats in summary.items():
        if not isinstance(stats, dict) or not all(
            isinstance(stats.get(key), (int, float)) for key in ("p50", "p95")
        ):
            raise ValueError(f"etapa '{stage}' sem p50/p95 numéricos")
    label = data.get("label")
    return (label if isinstance(label, str) and label else path.stem), summary


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "paths",
        nargs="*",
        type=Path,
        help="Arquivos com linhas [VOICE-LATENCY]. Padrão: logs/jarvis.log",
    )
    parser.add_argument(
        "--last",
        type=int,
        default=None,
        help="Usa só as últimas N linhas de cada tipo (turnos e TTFA).",
    )
    parser.add_argument("--label", default="coleta", help="Nome da coleta.")
    parser.add_argument(
        "--save",
        metavar="NOME_OU_ARQUIVO",
        help="Salva em data/voice-latency/<NOME>.json. "
        "Um valor com separador de caminho é usado como caminho literal.",
    )
    parser.add_argument(
        "--compare",
        metavar="NOME_OU_ARQUIVO",
        help="Compara a coleta atual com um snapshot salvo antes.",
    )
    parser.add_argument(
        "--markdown", action="store_true", help="Imprime tabelas em Markdown."
    )
    args = parser.parse_args()

    if args.last is not None and args.last <= 0:
        parser.error("--last precisa ser maior que zero")
    try:
        save_path = _snapshot_path(args.save) if args.save is not None else None
        compare_path = (
            _snapshot_path(args.compare) if args.compare is not None else None
        )
    except ValueError as exc:
        parser.error(str(exc))

    inputs = args.paths or [DEFAULT_LOG]
    try:
        turns, ttfa = parse_lines(_read_inputs(inputs))
    except OSError as exc:
        print(f"ERRO: não foi possível ler a entrada ({exc}).", file=sys.stderr)
        return 2

    if args.last is not None:
        turns = turns[-args.last :]
        ttfa = ttfa[-args.last :]
    if not turns and not ttfa:
        print(
            "ERRO: nenhuma linha [VOICE-LATENCY] válida nas entradas.\n"
            "Ligue JARVIS_VOICE_LATENCY_LOG=true e VITE_JARVIS_LATENCY_LOG=1 e "
            "verifique o caminho do log (JARVIS_LOG_DIR).",
            file=sys.stderr,
        )
        return 1

    summary = summarize(turns, ttfa)
    print(
        f"Coleta: {args.label} | turnos do servidor: {len(turns)} | "
        f"TTFA do navegador: {len(ttfa)}"
    )
    _print_summary(summary, markdown=args.markdown)

    if save_path is not None:
        print(f"Snapshot salvo em: {_save_snapshot(save_path, args.label, summary)}")

    if compare_path is not None:
        try:
            before_label, before = _load_snapshot(compare_path)
        except (OSError, ValueError) as exc:
            print(
                f"ERRO: não foi possível ler o snapshot {compare_path} ({exc}).",
                file=sys.stderr,
            )
            return 2
        _print_comparison(
            before_label, before, args.label, summary, markdown=args.markdown
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
