"""Authora CLI — `authora {version,db-init,demo,eval,serve,worker}`."""

from __future__ import annotations

import typer
from rich.console import Console
from rich.table import Table

from authora import __version__
from authora.config import get_settings
from authora.config.logging import configure_logging

app = typer.Typer(add_completion=False, help="Authora — prior-authorization packet-assembly agent.")
console = Console()


@app.command()
def version() -> None:
    """Print the version."""
    console.print(f"authora {__version__}")


@app.command("db-init")
def db_init() -> None:
    """Create the database (if missing) and all tables."""
    from authora.db.bootstrap import create_all, ensure_database

    created = ensure_database()
    create_all()
    console.print(f"[green]database ready[/green] (created={created})")


@app.command()
def demo(
    reset: bool = typer.Option(
        True,
        "--reset/--keep",
        help="Rebuild the schema for a clean, reproducible run (default). --keep preserves existing data.",
    ),
) -> None:
    """Seed a synthetic clinic + prior-auth requests, then assemble every packet end-to-end."""
    configure_logging()
    settings = get_settings()
    from sqlalchemy import select

    import authora.models  # noqa: F401 - register all tables before drop/create
    from authora.agent.runner import resolve_request
    from authora.db.base import Base
    from authora.db.bootstrap import create_all, ensure_database
    from authora.db.session import get_engine, session_scope
    from authora.models.auth import AuthRequest
    from authora.models.tenant import Tenant
    from authora.synthetic.generator import seed_demo

    ensure_database()
    if reset:
        Base.metadata.drop_all(get_engine())
    create_all()

    with session_scope() as s:
        summary = seed_demo(s, settings)
    console.print(
        f"[seed] clinic=[bold]{summary['tenant_slug']}[/bold] "
        f"requests={summary['requests_created']} policies={summary['policies']} "
        f"phi_redactions={summary['redactions']}"
    )

    table = Table(title="Authora — prior-auth packet assembly", show_lines=False)
    for col in ("request", "specialty", "cpt", "payer", "criteria", "band", "conf", "action", "route"):
        table.add_column(col)

    with session_scope() as s:
        tenant = s.scalars(select(Tenant).where(Tenant.slug == summary["tenant_slug"])).first()
        reqs = list(
            s.scalars(
                select(AuthRequest)
                .where(AuthRequest.tenant_id == tenant.id, AuthRequest.status == "new")
                .order_by(AuthRequest.received_at)
            )
        )
        for req in reqs:
            result = resolve_request(s, req.id)
            sc = result.scope
            route_color = "green" if result.route == "auto" else "yellow"
            table.add_row(
                req.spec_key or str(req.id)[:8],
                sc.specialty.value,
                sc.cpt,
                sc.payer,
                f"{sc.required_met}/{sc.required_total}",
                sc.predicted_band.value,
                f"{sc.confidence:.2f}",
                sc.decision_action.value,
                f"[{route_color}]{result.outcome}[/{route_color}]",
            )

    console.print(table)
    console.print(
        f"\n[bold]done[/bold] — run [cyan]authora eval[/cyan] for metrics, "
        f"or [cyan]authora serve[/cyan] then open {settings.app_base_url}"
    )


@app.command()
def eval() -> None:  # noqa: A001 - command name
    """Backtest the agent over labeled synthetic requests and print metrics."""
    configure_logging()
    settings = get_settings()
    from authora.db.session import session_scope
    from authora.eval.harness import run_eval

    with session_scope() as s:
        metrics, records = run_eval(s, settings.demo_brand_slug)

    table = Table(title="Authora — eval metrics (synthetic-v1)")
    table.add_column("metric")
    table.add_column("value", justify="right")
    for k, v in metrics.items():
        if isinstance(v, (list, dict)):
            continue  # the reliability curve is rendered separately below
        table.add_row(k, f"{v}")
    console.print(table)

    if metrics["uncited_met"]:
        console.print(f"[red]GUARDRAIL VIOLATION — uncited 'met' criteria: {metrics['uncited_met']}[/red]")
    else:
        console.print("[green]citation guardrail clean — every 'met' criterion is cited[/green]")

    if metrics["overconfident_wrong"]:
        console.print(
            f"[red]CALIBRATION VIOLATION — overconfident-wrong predictions: {metrics['overconfident_wrong']}[/red]"
        )
    else:
        console.print(
            "[green]never overconfidently wrong — no ≥0.8 approval prediction was denied " "(nor ≤0.2 approved)[/green]"
        )
    console.print(
        f"[bold]Calibration:[/bold] Brier {metrics['calibration_brier']:.3f}, "
        f"ECE {metrics['calibration_ece']:.3f} "
        f"[dim](Brier is bounded below by outcome variance; ECE is the calibration signal)[/dim]"
    )

    reliability = metrics.get("calibration_reliability", [])
    if reliability:
        rel = Table(title="reliability curve (predicted approval prob vs realized rate)")
        rel.add_column("prob bin")
        rel.add_column("n", justify="right")
        rel.add_column("mean predicted", justify="right")
        rel.add_column("actual approved", justify="right")
        for b in reliability:
            rel.add_row(
                f"{b['bin_lo']:.1f}–{b['bin_hi']:.1f}",
                str(b["n"]),
                f"{b['mean_pred']:.2f}",
                f"{b['mean_actual']:.2f}",
            )
        console.print(rel)

    crit_miss = [r["key"] for r in records if r["crit_ok"] != r["crit_total"]]
    route_miss = [r["key"] for r in records if r["pred_route"] != r["gt_route"]]
    if crit_miss:
        console.print(f"[yellow]criteria mismatches:[/yellow] {', '.join(crit_miss)}")
    if route_miss:
        console.print(f"[yellow]requests differing from ground-truth route:[/yellow] {', '.join(route_miss)}")
    else:
        console.print("[green]all requests match ground-truth routing[/green]")


@app.command()
def serve() -> None:
    """Run the FastAPI operator console."""
    import uvicorn

    settings = get_settings()
    uvicorn.run("authora.api.app:app", host=settings.app_host, port=settings.app_port, reload=False)


@app.command()
def worker() -> None:
    """Run an RQ worker (production async path)."""
    console.print(
        "[yellow]worker mode: production async path. The demo assembles packets inline via `authora demo`.[/yellow]"
    )


@app.command()
def mcp() -> None:
    """Expose the prior-auth engine over the Model Context Protocol (requires the [mcp] extra)."""
    try:
        from authora.mcp_server import mcp as server
    except ModuleNotFoundError:
        console.print(r"[red]MCP support is not installed.[/red] Install it with: pip install -e '.\[mcp]'")
        raise typer.Exit(code=1) from None
    console.print("[green]starting Authora MCP server[/green] (stdio) — tools: list_requests, get_request, …")
    server.run()


if __name__ == "__main__":
    app()
