"""Typer + Rich CLI for headless planning, rendering, exporting, plugin inspection & A/B benchmarking."""

from __future__ import annotations

import json
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

import beatframe.pipeline  # noqa: F401 - ensures all plugins register
from beatframe.core.commands import export_project_json_schema
from beatframe.core.config import list_profiles, load_pipeline_config
from beatframe.core.model_manager import ModelManager
from beatframe.core.registry import registry
from beatframe.export.audit import run_sync_audit
from beatframe.pipeline import BeatFrameEngine
from beatframe.schema.project import (
    MovementStyle,
    OutputSpec,
    PaceMode,
    ProjectDocument,
    StyleConfig,
    TransitionStyle,
)

app = typer.Typer(name="beatframe", help="BeatFrame — modular AI photo-to-music video engine.")
console = Console()


@app.command()
def plugins() -> None:
    """List every modular slot and all registered AI/algorithm plugins."""
    slots = registry.list_slots()
    table = Table(title="BeatFrame Registered Modular Plugins")
    table.add_column("Slot", style="cyan")
    table.add_column("Provider", style="green")
    table.add_column("Licence")
    table.add_column("Available")
    table.add_column("Description")
    for slot, entries in slots.items():
        for e in entries:
            avail = (
                "[green]yes[/green]" if e["available"] else f"[yellow]no ({e['status']})[/yellow]"
            )
            table.add_row(slot, e["name"], e["licence"], avail, e["description"])
    console.print(table)


@app.command()
def profiles() -> None:
    """List available PipelineConfig YAML profiles."""
    for p in list_profiles():
        console.print(f"• {p}")


@app.command()
def models(
    download: list[str] = typer.Option(
        [], "--download", "-d", help="Download these model ids now ('all' for every model)"
    ),
) -> None:
    """Inspect model manifest, licences, and local download status (optionally download)."""
    mm = ModelManager()
    wanted = [m["id"] for m in mm.list_models()] if "all" in download else download
    for mid in wanted:
        console.print(f"Downloading {mid}...")
        path = mm.ensure_model(mid)
        console.print(f"  [green]{path}[/green]" if path else "  [red]failed[/red]")
    table = Table(title="BeatFrame Model Manifest")
    table.add_column("ID", style="cyan")
    table.add_column("Slot")
    table.add_column("Licence")
    table.add_column("Tier")
    table.add_column("Downloaded")
    for m in mm.list_models():
        dl = "[green]yes[/green]" if m["downloaded"] else "[dim]not yet[/dim]"
        table.add_row(m["id"], m["slot"], m["licence"], m["tier"], dl)
    console.print(table)


@app.command()
def make(
    photos: Path = typer.Argument(..., help="Folder of photos"),
    audio: Path = typer.Argument(..., help="Input song (MP3/WAV)"),
    out_project: Path = typer.Option(Path("project.json"), "--project", "-o"),
    render_mp4: Path | None = typer.Option(None, "--mp4", help="Optional MP4 output path"),
    export_resolve: Path | None = typer.Option(
        None, "--resolve", help="Optional Resolve FCPXML package folder"
    ),
    profile: str = typer.Option(
        "auto", "--profile", "-p", help="auto = full_gpu with a GPU AI runtime, else lite_cpu"
    ),
    override: list[str] = typer.Option(
        [], "--override", help="Config override e.g. planner.cut_planner.provider=greedy_beat_snap"
    ),
    pace: PaceMode = typer.Option(PaceMode.AUTO, "--pace"),
    movement: MovementStyle = typer.Option(MovementStyle.NORMAL, "--movement"),
    transitions: TransitionStyle = typer.Option(TransitionStyle.MIXED, "--transitions"),
    fps: int = typer.Option(60, "--fps"),
    aspect: str = typer.Option(
        "16:9", "--aspect", "-a", help="Output format: 16:9, 9:16 (vertical), 1:1 or 4:5"
    ),
    width: int | None = typer.Option(None, "--width", help="Custom width (overrides --aspect)"),
    height: int | None = typer.Option(None, "--height", help="Custom height (overrides --aspect)"),
    seed: int = typer.Option(42, "--seed"),
) -> None:
    """Analyze photos + song, generate synced Project JSON, and optionally render MP4 / Resolve export."""
    cfg = load_pipeline_config(profile, overrides=override)
    engine = BeatFrameEngine(cfg)
    if width or height:
        if not (width and height):
            raise typer.BadParameter("--width and --height must be given together")
        out_spec = OutputSpec(aspect=f"{width}:{height}", width=width, height=height, fps=(fps, 1))
    else:
        try:
            out_spec = OutputSpec.for_aspect(aspect, fps=(fps, 1))
        except ValueError as exc:
            raise typer.BadParameter(str(exc), param_hint="--aspect") from exc
    style = StyleConfig(pace=pace, movement=movement, transitions=transitions, seed=seed)

    def _cb(msg: str, pct: float) -> None:
        console.print(f"[cyan][{int(pct * 100):3d}%][/cyan] {msg}")

    project, _ = engine.create_project(
        [photos], audio, output=out_spec, style=style, progress_cb=_cb
    )
    out_project.parent.mkdir(parents=True, exist_ok=True)
    out_project.write_text(project.model_dump_json(indent=2, by_alias=True), encoding="utf-8")
    console.print(f"[green]Saved project -> {out_project}[/green]")

    if project.fit_report:
        console.print(
            f"[bold]Fit ({project.fit_report.state.value}):[/bold] {project.fit_report.message}"
        )
    if project.timeline.planner_trace:
        console.print(
            f"[dim]Planned {len(project.timeline.shots)} shots in {project.timeline.planner_trace.get('elapsed_ms')} ms[/dim]"
        )

    if render_mp4:
        console.print(f"Rendering MP4 -> {render_mp4} ...")
        engine.render_mp4(project, render_mp4)
        console.print(f"[green]Rendered MP4 -> {render_mp4}[/green]")

    if export_resolve:
        res = engine.export_nle(project, export_resolve)
        console.print(f"[green]Exported Resolve package ({res.mode}) -> {res.fcpxml_path}[/green]")


@app.command()
def bench(
    photos: Path = typer.Argument(..., help="Folder of photos"),
    audio: Path = typer.Argument(..., help="Input audio"),
    profile_a: str = typer.Option("fast_dev", "--a"),
    override_a: list[str] = typer.Option([], "--override-a"),
    profile_b: str = typer.Option("fast_dev", "--b"),
    override_b: list[str] = typer.Option(
        ["planner.cut_planner.provider=greedy_beat_snap"], "--override-b"
    ),
) -> None:
    """A/B benchmark two modular algorithm/model configurations side-by-side on the same inputs."""
    cfg_a = load_pipeline_config(profile_a, overrides=override_a)
    cfg_b = load_pipeline_config(profile_b, overrides=override_b)
    proj_a, _ = BeatFrameEngine(cfg_a).create_project([photos], audio)
    proj_b, _ = BeatFrameEngine(cfg_b).create_project([photos], audio)

    def _stats(proj: ProjectDocument) -> tuple[float, float, float, float]:
        shots = proj.timeline.shots
        fps = proj.output.fps_float
        durs = [s.duration_frames / fps for s in shots]
        chorus = [s.duration_frames / fps for s in shots if s.section_label == "chorus"]
        verse = [s.duration_frames / fps for s in shots if s.section_label == "verse"]
        strong_pct = (
            sum(1 for s in shots if s.anchor.level in ("section", "phrase", "downbeat"))
            / max(1, len(shots))
            * 100.0
        )
        return (
            sum(durs) / max(1, len(durs)),
            sum(chorus) / max(1, len(chorus)) if chorus else 0.0,
            sum(verse) / max(1, len(verse)) if verse else 0.0,
            strong_pct,
        )

    sa, sb = _stats(proj_a), _stats(proj_b)
    table = Table(title="BeatFrame A/B Modular Benchmark")
    table.add_column("Metric")
    table.add_column(f"Config A ({cfg_a.planner.cut_planner.provider})")
    table.add_column(f"Config B ({cfg_b.planner.cut_planner.provider})")
    table.add_row("Mean shot (s)", f"{sa[0]:.2f}", f"{sb[0]:.2f}")
    table.add_row("Chorus mean (s)", f"{sa[1]:.2f}", f"{sb[1]:.2f}")
    table.add_row("Verse mean (s)", f"{sa[2]:.2f}", f"{sb[2]:.2f}")
    table.add_row("Downbeat+ cuts (%)", f"{sa[3]:.1f}%", f"{sb[3]:.1f}%")
    table.add_row(
        "Plan time (ms)",
        str(proj_a.timeline.planner_trace.get("elapsed_ms")),
        str(proj_b.timeline.planner_trace.get("elapsed_ms")),
    )
    console.print(table)


@app.command()
def audit(
    video: Path = typer.Argument(..., help="Rendered MP4 path"),
    project_json: Path = typer.Argument(..., help="Project JSON path"),
) -> None:
    """Run automated Sync Audit comparing rendered visual cuts against planned beats."""
    proj = ProjectDocument.model_validate_json(project_json.read_text(encoding="utf-8"))
    report = run_sync_audit(video, proj)
    console.print(report)
    if not report.passed:
        raise typer.Exit(code=1)


@app.command("schema-export")
def schema_export(out: Path = typer.Option(Path("project.schema.json"), "--out")) -> None:
    """Export canonical ProjectDocument JSON Schema (used to generate TypeScript UI types)."""
    schema = export_project_json_schema()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(schema, indent=2), encoding="utf-8")
    console.print(f"[green]Wrote JSON Schema -> {out}[/green]")


if __name__ == "__main__":
    app()
