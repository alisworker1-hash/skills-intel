from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from . import DEFAULT_CACHE, Exporter, SkillsIntelligence

app = typer.Typer(name="skills-intel", add_completion=False)
console = Console()


def _db(cache_dir: Path = DEFAULT_CACHE) -> SkillsIntelligence:
    return SkillsIntelligence(cache_dir=cache_dir, auto_download=False)


def _ensure_loaded(si: SkillsIntelligence) -> None:
    if not si.db.get_all_occupations():
        si.db.download()


@app.command()
def download(force: bool = typer.Option(False, "--force")) -> None:
    si = _db()
    si.db.download(force=force)
    console.print(f"Downloaded O*NET database version: {si.db.version()}")


@app.command()
def search(query: str, top: int = typer.Option(20, "--top"), group: str | None = typer.Option(None, "--group")) -> None:
    si = _db()
    _ensure_loaded(si)
    results = si.search.search(query, top_n=top)
    if group:
        results = [occ for occ in results if occ.soc_major_group == group]
    table = Table(title=f"Search results for '{query}'")
    table.add_column("Code")
    table.add_column("Title")
    table.add_column("Top 3 Skills")
    for occ in results:
        skills = ", ".join(f"{s.name} ({s.importance:.1f})" for s in occ.top_skills[:3])
        table.add_row(occ.code, occ.title, skills)
    console.print(table)


@app.command()
def skills(query: str, min_importance: float = typer.Option(3.0, "--min-importance")) -> None:
    si = _db()
    _ensure_loaded(si)
    results = si.search.by_skill(query, min_importance=min_importance)
    table = Table(title=f"Occupations requiring {query}")
    table.add_column("Title")
    table.add_column("Importance")
    table.add_column("Level")
    for occ in results:
        for skill in occ.skills:
            if query.lower() in skill.name.lower() and skill.importance >= min_importance:
                table.add_row(occ.title, f"{skill.importance:.1f}", f"{skill.level:.1f}")
                break
    console.print(table)


@app.command()
def info(code: str) -> None:
    si = _db()
    _ensure_loaded(si)
    occ = si.db.get_occupation(code)
    if occ is None:
        raise typer.Exit(code=1)
    console.print(Panel.fit(f"{occ.title}\n\n{occ.description}", title=occ.code))
    for title, items in [("Skills", occ.skills), ("Knowledge", occ.knowledge), ("Tasks", occ.tasks)]:
        table = Table(title=title)
        table.add_column("Name")
        table.add_column("Importance")
        table.add_column("Level")
        for item in items:
            name = getattr(item, "name", getattr(item, "description", ""))
            importance = getattr(item, "importance", 0.0)
            level = getattr(item, "level", 0.0)
            table.add_row(name, f"{importance:.1f}", f"{level:.1f}")
        console.print(table)


@app.command()
def taxonomy(top: int = typer.Option(20, "--top")) -> None:
    si = _db()
    _ensure_loaded(si)
    taxonomy = si.search.skill_taxonomy()
    table = Table(title="Skill taxonomy")
    table.add_column("Skill")
    table.add_column("Occupations")
    for skill, occs in list(taxonomy.items())[:top]:
        table.add_row(skill, str(len(occs)))
    console.print(table)


@app.command()
def export(
    format: str = typer.Option(..., "--format"),
    out: Path = typer.Option(..., "--out"),
    query: str | None = typer.Option(None, "--query"),
    group: str | None = typer.Option(None, "--group"),
) -> None:
    si = _db()
    _ensure_loaded(si)
    occupations = si.occupations
    if query:
        occupations = si.search.search(query, top_n=len(occupations))
    if group:
        occupations = [occ for occ in occupations if occ.soc_major_group == group]
    exporter = Exporter(occupations)
    if format == "json":
        exporter.to_json(out, occupations)
    elif format == "csv":
        exporter.to_csv(out, occupations)
    elif format == "hermes":
        exporter.to_hermes(out, occupations)
    elif format == "matrix":
        exporter.skill_matrix(out)
    else:
        raise typer.Exit(code=1)


@app.command()
def groups() -> None:
    si = _db()
    _ensure_loaded(si)
    table = Table(title="SOC groups")
    table.add_column("Code")
    table.add_column("Description")
    for code, desc in si.search.soc_groups().items():
        table.add_row(code, desc)
    console.print(table)


DEFAULT_DB = Path.home() / ".skills-intel" / "jobs.db"


@app.command()
def scrape(
    pages: int = typer.Option(10, "--pages", help="Arbeit Now pages to fetch"),
    db: Path = typer.Option(DEFAULT_DB, "--db"),
) -> None:
    "Scrape Arbeit Now + RemoteOK (free, no key) for clerical/office job postings."
    from .scrape.scraper import JobScraper
    scraper = JobScraper(db)
    result = scraper.run(arbeitnow_pages=pages)
    console.print(f"Done — [green]{result['new']} new[/] postings")
    s = scraper.stats()
    console.print(f"Total in DB: [bold]{s['total_postings']}[/] across {s['titles_covered']} titles")


@app.command("scrape-stats")
def scrape_stats(db: Path = typer.Option(DEFAULT_DB, "--db")) -> None:
    "Show skill frequency stats from scraped job postings."
    from .scrape.scraper import JobScraper
    scraper = JobScraper(db)
    s = scraper.stats()
    console.print(f"[bold]{s['total_postings']}[/] postings, {s['titles_covered']} titles covered")
    t = Table(title="Top tech tools in job postings")
    t.add_column("Tool")
    t.add_column("Postings", justify="right")
    for tool, n in s["top_tech_tools"]:
        t.add_row(tool, str(n))
    console.print(t)
    t2 = Table(title="Top O*NET skills in job postings")
    t2.add_column("Skill")
    t2.add_column("Postings", justify="right")
    for skill, n in s["top_onet_skills"]:
        t2.add_row(skill, str(n))
    console.print(t2)


@app.command("scrape-export")
def scrape_export(
    out: Path = typer.Option(Path("jobs_skills.csv"), "--out"),
    db: Path = typer.Option(DEFAULT_DB, "--db"),
) -> None:
    "Export scraped postings to CSV."
    from .scrape.scraper import JobScraper
    JobScraper(db).export_csv(out)
    console.print(f"Exported to [bold]{out}[/]")


@app.command("bls-scrape")
def bls_scrape(
    db: Path = typer.Option(DEFAULT_DB, "--db"),
    force: bool = typer.Option(False, "--force"),
) -> None:
    "Scrape all BLS Occupational Outlook Handbook pages (duties, pay, outlook, education)."
    from .scrape.bls_ooh import BLSOOHScraper
    scraper = BLSOOHScraper(db)
    result = scraper.run(force=force)
    console.print(f"Done — [green]{result['new']} new[/] pages scraped, {result['skipped']} skipped")
    s = scraper.stats()
    console.print(f"Total: [bold]{s['total_pages']}[/] pages, avg pay ${s['avg_pay']:,}")


@app.command("bls-stats")
def bls_stats(db: Path = typer.Option(DEFAULT_DB, "--db")) -> None:
    "Show BLS OOH scrape stats."
    from .scrape.bls_ooh import BLSOOHScraper
    s = BLSOOHScraper(db).stats()
    console.print(f"[bold]{s['total_pages']}[/] pages scraped, avg pay ${s['avg_pay']:,}")
    t = Table(title="By category")
    t.add_column("Category")
    t.add_column("Pages", justify="right")
    for cat, n in s["by_category"].items():
        t.add_row(cat, str(n))
    console.print(t)
    t2 = Table(title="By job outlook")
    t2.add_column("Outlook")
    t2.add_column("Occupations", justify="right")
    for label, n in s["by_outlook"].items():
        t2.add_row(label, str(n))
    console.print(t2)


@app.command("bls-export")
def bls_export(
    out: Path = typer.Option(Path("bls_ooh.csv"), "--out"),
    db: Path = typer.Option(DEFAULT_DB, "--db"),
) -> None:
    "Export BLS OOH data to CSV."
    from .scrape.bls_ooh import BLSOOHScraper
    BLSOOHScraper(db).export_csv(out)
    console.print(f"Exported to [bold]{out}[/]")


@app.command("video-scrape")
def video_scrape(
    db: Path = typer.Option(DEFAULT_DB, "--db"),
    limit: int = typer.Option(50, "--limit", help="Max occupation titles to fetch videos for"),
) -> None:
    "Fetch career preview videos for occupations (YouTube via yt-dlp or CareerOneStop API)."
    from .scrape.videos import VideoScraper
    si = _db()
    _ensure_loaded(si)
    titles = [occ.title for occ in si.occupations[:limit]]
    scraper = VideoScraper(db)
    result = scraper.run(titles)
    console.print(f"Done — [green]{result['new']} new[/] videos for {result['total_titles']} titles")
    s = scraper.stats()
    console.print(f"Total: [bold]{s['total_videos']}[/] videos covering {s['titles_covered']} titles")


@app.command("video-stats")
def video_stats(db: Path = typer.Option(DEFAULT_DB, "--db")) -> None:
    "Show video scrape stats."
    from .scrape.videos import VideoScraper
    s = VideoScraper(db).stats()
    console.print(f"[bold]{s['total_videos']}[/] videos, {s['titles_covered']} titles covered")
    for src, n in s["by_source"].items():
        console.print(f"  {src}: {n}")


@app.command("wages-scrape")
def wages_scrape(db: Path = typer.Option(DEFAULT_DB, "--db")) -> None:
    "Download BLS OEWS national wage data for all occupations."
    from .scrape.oews import OEWSScraper
    scraper = OEWSScraper(db)
    result = scraper.run_national()
    console.print(f"OEWS — [green]{result['new']} new[/] occupation wage rows")
    s = scraper.stats()
    console.print(f"Total: [bold]{s['total_occupations']}[/], avg median salary: ${s['avg_median']:,}")
    t = Table(title="Top-paying occupations")
    t.add_column("Title")
    t.add_column("Median Salary", justify="right")
    for title, sal in s["top_paying"][:8]:
        t.add_row(title, f"${sal:,}" if sal else "N/A")
    console.print(t)


@app.command("projections-scrape")
def projections_scrape(db: Path = typer.Option(DEFAULT_DB, "--db")) -> None:
    "Download BLS 10-year employment projections for all occupations."
    from .scrape.projections import ProjectionsScraper
    scraper = ProjectionsScraper(db)
    result = scraper.run()
    console.print(f"Projections — [green]{result['new']} occupations[/] loaded")
    s = scraper.stats()
    console.print(f"Total: [bold]{s['total']}[/], avg growth: {s['avg_growth_pct']}%")
    t = Table(title="Fastest growing occupations")
    t.add_column("Title")
    t.add_column("Growth %", justify="right")
    t.add_column("Annual Openings", justify="right")
    for title, pct, openings in s["fastest_growing"][:8]:
        t.add_row(title, f"{pct:.1f}%", f"{openings:,}" if openings else "")
    console.print(t)


@app.command("onet-web-scrape")
def onet_web_scrape(
    db: Path = typer.Option(DEFAULT_DB, "--db"),
    limit: int = typer.Option(0, "--limit", help="Max occupations (0=all)"),
    group: str | None = typer.Option(None, "--group", help="SOC major group code e.g. 43"),
) -> None:
    "Scrape O*NET online detail pages (wages, personality, RIASEC, work context)."
    from .scrape.onet_web import OnetWebScraper
    si = _db()
    _ensure_loaded(si)
    occs = si.occupations
    if group:
        occs = [o for o in occs if o.soc_major_group == group]
    if limit:
        occs = occs[:limit]
    codes = [o.code for o in occs]
    scraper = OnetWebScraper(db)
    result = scraper.run(codes)
    console.print(f"O*NET web — [green]{result['new']} new[/] of {result['total']} pages")
    s = scraper.stats()
    console.print(f"Total: [bold]{s['total']}[/] with personality: {s['with_personality']}")


@app.command("muse-scrape")
def muse_scrape(
    db: Path = typer.Option(DEFAULT_DB, "--db"),
    pages: int = typer.Option(10, "--pages", help="Pages per category"),
) -> None:
    "Scrape The Muse job board (free API, no key, 9 office/admin categories)."
    from .scrape.muse import MuseScraper
    scraper = MuseScraper(db)
    result = scraper.run(pages_per_category=pages)
    console.print(f"Muse — [green]{result['new']} new[/] postings")


@app.command("salary-stats")
def salary_stats(db: Path = typer.Option(DEFAULT_DB, "--db")) -> None:
    "Show merged salary statistics from all sources."
    from .scrape.salary_data import build_salary_view
    s = build_salary_view(db)
    console.print(f"[bold]{s['total_with_salary']}[/] occupations with salary data")
    console.print(f"Avg median salary: ${s['avg_salary']:,} | Range: ${s['min_salary']:,} – ${s['max_salary']:,}")
    console.print(f"Bright Outlook occupations: [green]{s['bright_outlook_count']}[/]")
    t = Table(title="Top-paying occupations (O*NET wage data)")
    t.add_column("SOC Code")
    t.add_column("Annual Median", justify="right")
    t.add_column("Hourly")
    t.add_column("Outlook")
    for code, annual, hourly, outlook in s["top_paying"][:10]:
        t.add_row(code, f"${annual:,}" if annual else "", f"${hourly:.2f}" if hourly else "", outlook or "")
    console.print(t)


@app.command("automation")
def automation_cmd(
    top: int = typer.Option(20, "--top"),
    group: str | None = typer.Option(None, "--group"),
    risk: str | None = typer.Option(None, "--risk", help="Filter: Low/Medium/High/Very High"),
) -> None:
    "Score occupations by automation risk (computed from O*NET Work Activities)."
    from .automation import score_all
    si = _db()
    _ensure_loaded(si)
    occs = si.occupations
    if group:
        occs = [o for o in occs if o.soc_major_group == group]
    scores = score_all(occs)
    if risk:
        scores = [s for s in scores if s.risk_level.lower() == risk.lower()]
    scores.sort(key=lambda s: s.score, reverse=True)
    t = Table(title="Automation Risk Scores")
    t.add_column("Code")
    t.add_column("Title")
    t.add_column("Score", justify="right")
    t.add_column("Risk")
    t.add_column("Top Automatable Activities")
    for s in scores[:top]:
        t.add_row(s.soc_code, s.title[:35], f"{s.score:.1%}", s.risk_level,
                  ", ".join(s.top_automatable[:2]))
    console.print(t)


@app.command("demand")
def demand_cmd(
    db: Path = typer.Option(DEFAULT_DB, "--db"),
    title: str | None = typer.Option(None, "--title", help="Filter by job title keyword"),
    top: int = typer.Option(20, "--top"),
) -> None:
    "Show skills demand from scraped job postings."
    from .demand import occupation_demand_report, skills_by_job_title
    if title:
        d = skills_by_job_title(db, title, top_n=top)
        console.print(f"[bold]Job postings for '{title}':[/] {d['total_postings']}")
        if d.get("top_tech_tools"):
            t = Table(title="Top Tech Tools")
            t.add_column("Tool")
            t.add_column("Count", justify="right")
            for item in d["top_tech_tools"][:top]:
                t.add_row(item["tool"], str(item["count"]))
            console.print(t)
        if d.get("top_skills"):
            t2 = Table(title="Top O*NET Skills")
            t2.add_column("Skill")
            t2.add_column("Count", justify="right")
            for item in d["top_skills"][:top]:
                t2.add_row(item["skill"], str(item["count"]))
            console.print(t2)
        if d.get("certifications"):
            console.print("Certs: " + ", ".join(f"{c['cert']} ({c['count']})" for c in d["certifications"][:5]))
    else:
        report = occupation_demand_report(db, top_n=top)
        t = Table(title=f"Top Tech Tools in Job Market ({report['sources'][0]['count'] if report['sources'] else 0}+ postings)")
        t.add_column("Tool")
        t.add_column("Count", justify="right")
        t.add_column("% of Postings", justify="right")
        for item in report["top_tech_tools"][:top]:
            t.add_row(item["tool"], str(item["count"]), f"{item.get('pct_of_postings',0)}%")
        console.print(t)

        t2 = Table(title="Top O*NET Skills in Demand")
        t2.add_column("Skill")
        t2.add_column("Count", justify="right")
        t2.add_column("% of Postings", justify="right")
        for item in report["top_onet_skills"][:top]:
            t2.add_row(item["skill"], str(item["count"]), f"{item.get('pct_of_postings',0)}%")
        console.print(t2)

        console.print("\nSources: " + " | ".join(f"{s['source']}:{s['count']}" for s in report["sources"][:6]))


@app.command("onet-details-scrape")
def onet_details_scrape(
    db: Path = typer.Option(DEFAULT_DB, "--db"),
    force: bool = typer.Option(False, "--force"),
) -> None:
    "Scrape O*NET details pages for abilities, tasks, essential skills, career interests."
    from .scrape.onet_api import OnetDetailsScraper
    si = _db()
    _ensure_loaded(si)
    codes = [o.code for o in si.occupations]
    scraper = OnetDetailsScraper(db, delay=1.0)
    result = scraper.run(codes, force=force)
    console.print(f"O*NET details — [green]{result['scraped']} scraped[/] / {result['total']} total")


@app.command("onet-details-stats")
def onet_details_stats(db: Path = typer.Option(DEFAULT_DB, "--db")) -> None:
    "Show O*NET details scrape coverage."
    from .scrape.onet_api import OnetDetailsScraper
    scraper = OnetDetailsScraper(db)
    s = scraper.stats()
    console.print(s)


@app.command("cos-scrape")
def cos_scrape(
    db: Path = typer.Option(DEFAULT_DB, "--db"),
    force: bool = typer.Option(False, "--force"),
) -> None:
    "Scrape CareerOneStop for wages and outlook (requires CAREERONESTOP_USER_ID/TOKEN)."
    import os
    from .scrape.careeronestop import CareerOneStopScraper
    si = _db()
    _ensure_loaded(si)
    if not os.environ.get("CAREERONESTOP_USER_ID"):
        console.print("[yellow]Warning: CAREERONESTOP_USER_ID not set, using web fallback[/]")
    codes = [o.code for o in si.occupations]
    scraper = CareerOneStopScraper(db)
    result = scraper.run(codes, force=force)
    console.print(f"CareerOneStop — [green]{result['scraped']} scraped[/] / {result['total']}")


@app.command("tech-scrape")
def tech_scrape(db: Path = typer.Option(DEFAULT_DB, "--db")) -> None:
    "Scrape Remotive.com + Himalayas.app for tech/ops job postings with salary data."
    from .scrape.github_jobs import TechJobScraper
    scraper = TechJobScraper(db)
    result = scraper.run()
    console.print(f"Tech jobs — [green]{result['new']} new[/] postings")


@app.command("smb")
def smb_cmd(
    db: Path = typer.Option(DEFAULT_DB, "--db"),
    top: int = typer.Option(20, "--top"),
    group: str | None = typer.Option(None, "--group", help="SOC major group code e.g. 43"),
    min_risk: float = typer.Option(0.35, "--min-risk"),
) -> None:
    "Find highest-ROI SMB automation opportunities from occupation + market data."
    from .smb_intel import find_smb_opportunities
    si = _db()
    _ensure_loaded(si)
    groups = [group] if group else None
    opps = find_smb_opportunities(si.occupations, db, top_n=top,
                                   min_automation_risk=min_risk, soc_groups=groups)
    t = Table(title="SMB Automation Opportunities")
    t.add_column("Score", justify="right")
    t.add_column("Code")
    t.add_column("Title")
    t.add_column("Auto%", justify="right")
    t.add_column("Wage", justify="right")
    t.add_column("Jobs", justify="right")
    t.add_column("Tags")
    for o in opps:
        wage_str = f"${o.wage_annual/1000:.0f}k" if o.wage_annual else "—"
        t.add_row(
            f"{o.opportunity_score:.1f}",
            o.soc_code,
            o.title[:35],
            f"{o.automation_risk:.0%}",
            wage_str,
            str(o.job_market_demand),
            ", ".join(o.automation_tags[:2]),
        )
    console.print(t)


@app.command("jobicy-scrape")
def jobicy_scrape(db: Path = typer.Option(DEFAULT_DB, "--db")) -> None:
    "Scrape Jobicy.com for remote jobs with salary data across 20+ industry categories."
    from .scrape.jobicy import scrape_jobicy
    result = scrape_jobicy(db)
    console.print(f"Jobicy — [green]{result['new']} new[/] postings")


@app.command("export-rich")
def export_rich(
    format: str = typer.Option("json", "--format", help="json or hermes"),
    out: Path = typer.Option(Path("occupations_rich.json"), "--out"),
    db: Path = typer.Option(DEFAULT_DB, "--db"),
    query: str | None = typer.Option(None, "--query"),
    group: str | None = typer.Option(None, "--group"),
) -> None:
    "Export richly enriched occupation profiles (O*NET + wages + projections + job signals)."
    from .export_rich import RichExporter
    si = _db()
    _ensure_loaded(si)
    occupations = si.occupations
    if query:
        occupations = si.search.search(query, top_n=len(occupations))
    if group:
        occupations = [o for o in occupations if o.soc_major_group == group]
    exporter = RichExporter(occupations, db)
    if format == "json":
        exporter.to_json(out)
        console.print(f"Exported [bold]{len(occupations)}[/] profiles to [bold]{out}[/]")
    elif format == "hermes":
        n = exporter.to_hermes(out)
        console.print(f"Exported [bold]{n}[/] Hermes YAML files to [bold]{out}/[/]")


@app.command("transition")
def transition_cmd(
    from_code: str = typer.Argument(help="Current SOC code (e.g. 43-6011.00)"),
    to_code: str = typer.Argument(help="Target SOC code (e.g. 15-1252.00)"),
) -> None:
    "Analyze career transition: skill gaps, difficulty, automation risk delta."
    from .career import analyze_transition
    si = _db()
    _ensure_loaded(si)
    src = si.db.get_occupation(from_code)
    tgt = si.db.get_occupation(to_code)
    if not src:
        console.print(f"[red]Not found:[/] {from_code}")
        raise typer.Exit(1)
    if not tgt:
        console.print(f"[red]Not found:[/] {to_code}")
        raise typer.Exit(1)
    result = analyze_transition(src, tgt, si.occupations)

    console.print(Panel.fit(result.summary, title="Career Transition Analysis"))

    t1 = Table(title=f"Automation Risk: {src.title} → {tgt.title}")
    t1.add_column("")
    t1.add_column("Score")
    t1.add_column("Level")
    t1.add_row("From", f"{result.automation_from:.1%}", "")
    t1.add_row("To",   f"{result.automation_to:.1%}",   "")
    t1.add_row("Delta", f"{result.automation_delta:+.1%}", "Safer" if result.automation_delta > 0 else "Riskier")
    console.print(t1)

    if result.skill_gaps:
        tgap = Table(title="Skill Gaps (biggest first)")
        tgap.add_column("Skill")
        tgap.add_column("Need")
        tgap.add_column("Have")
        tgap.add_column("Gap")
        for g in result.skill_gaps[:10]:
            tgap.add_row(g.name, f"{g.required_importance:.1f}", f"{g.current_importance:.1f}", f"{g.gap:.1f}")
        console.print(tgap)

    if result.transferable_skills:
        console.print(f"\n[green]Transferable skills ({len(result.transferable_skills)}):[/] " +
                      ", ".join(result.transferable_skills[:8]))

    if result.shared_knowledge:
        console.print("[blue]Shared knowledge:[/] " + ", ".join(result.shared_knowledge[:5]))


@app.command("similar")
def similar_cmd(
    code: str = typer.Argument(help="SOC code to find similar occupations for"),
    top: int = typer.Option(10, "--top"),
) -> None:
    "Find most similar occupations by skill overlap."
    from .career import find_similar_occupations
    si = _db()
    _ensure_loaded(si)
    occ = si.db.get_occupation(code)
    if not occ:
        console.print(f"[red]Not found:[/] {code}")
        raise typer.Exit(1)
    results = find_similar_occupations(occ, si.occupations, top_n=top)
    t = Table(title=f"Similar to: {occ.title}")
    t.add_column("Code")
    t.add_column("Title")
    t.add_column("Similarity", justify="right")
    t.add_column("Job Zone")
    t.add_column("Same Group")
    for other, sim in results:
        same = "✓" if other.soc_major_group == occ.soc_major_group else ""
        t.add_row(other.code, other.title[:40], f"{sim:.1%}", str(other.job_zone), same)
    console.print(t)


@app.command("wwr-scrape")
def wwr_scrape() -> None:
    "Scrape We Work Remotely RSS feed (10 business/admin/sales categories)."
    from .scrape.weworkremotely import scrape_weworkremotely
    db = DEFAULT_DB
    console.print("Scraping We Work Remotely...")
    result = scrape_weworkremotely(db)
    console.print(f"[green]Done.[/] New postings: {result['new']} across {result['categories']} categories.")


@app.command("agent-prompts-scrape")
def agent_prompts_scrape() -> None:
    "Scrape agent prompts, system prompts, and workflow templates from GitHub + n8n."
    from .scrape.agent_prompts import scrape_agent_prompts, task_type_breakdown
    db = DEFAULT_DB
    console.print("Scraping agent prompts and templates...")
    result = scrape_agent_prompts(db)
    console.print(f"[green]Done.[/] Total prompts: {result['total']}")
    for src, n in result["by_source"].items():
        console.print(f"  {src}: {n}")
    breakdown = task_type_breakdown(db)
    if breakdown:
        console.print("\nBy task type:")
        for row in breakdown:
            console.print(f"  {row['task_type']}: {row['count']}")


@app.command("agent-prompts")
def agent_prompts_query(
    task: str | None = typer.Option(None, "--task", help="Filter by task type (email, scheduling, customer_service, etc.)"),
    keyword: str | None = typer.Option(None, "--keyword", "-k"),
    top: int = typer.Option(10, "--top"),
) -> None:
    "Query agent prompts and templates."
    from .scrape.agent_prompts import query_prompts, task_type_breakdown
    db = DEFAULT_DB
    if not task and not keyword:
        # Show breakdown
        breakdown = task_type_breakdown(db)
        if not breakdown:
            console.print("[yellow]No prompts found. Run: skills-intel agent-prompts-scrape[/]")
            return
        table = Table(title="Agent Prompts by Task Type")
        table.add_column("Task Type")
        table.add_column("Count", justify="right")
        for row in breakdown:
            table.add_row(row["task_type"], str(row["count"]))
        console.print(table)
        return
    rows = query_prompts(db, task_type=task, keyword=keyword, top_n=top)
    if not rows:
        console.print("[yellow]No matching prompts found.[/]")
        return
    for r in rows:
        console.print(Panel(
            r["prompt_text"][:600] + ("..." if len(r["prompt_text"]) > 600 else ""),
            title=f"[bold]{r['title']}[/] ({r['task_type']}) — {r['source_repo']}",
        ))


@app.command("ai-exposure")
def ai_exposure_cmd(
    title: str | None = typer.Option(None, "--title", "-t", help="Look up a specific occupation"),
    top: int = typer.Option(20, "--top"),
    save_db: bool = typer.Option(False, "--save-db", help="Save all 342 scores to jobs.db"),
) -> None:
    "Show karpathy/jobs AI exposure scores (0-10) for BLS occupations."
    from .ai_exposure import all_scores, lookup, save_to_db
    db = DEFAULT_DB
    if save_db:
        n = save_to_db(db)
        console.print(f"[green]Saved {n} AI exposure scores to DB.[/]")
        return
    if title:
        hit = lookup(title)
        if hit:
            console.print(Panel(
                f"[bold]AI Exposure: {hit.exposure}/10[/]\n\n{hit.rationale}",
                title=f"{hit.title} (matched: {hit.match_similarity:.0%})",
            ))
        else:
            console.print(f"[yellow]No match found for '{title}'[/]")
        return
    scores = all_scores()
    scores.sort(key=lambda s: s.exposure, reverse=True)
    table = Table(title=f"AI Exposure Scores — Top {top} (karpathy/jobs)")
    table.add_column("Score", justify="center")
    table.add_column("Occupation")
    for s in scores[:top]:
        bar = "█" * s.exposure + "░" * (10 - s.exposure)
        table.add_row(f"{s.exposure}/10 {bar}", s.title)
    console.print(table)


@app.command("fetch-ai-exposure")
def fetch_ai_exposure() -> None:
    "Download karpathy/jobs AI exposure data (342 BLS occupations, scores 0-10)."
    import urllib.request
    import base64
    import json as _json
    console.print("Downloading karpathy/jobs AI exposure scores...")
    url = "https://api.github.com/repos/karpathy/jobs/contents/scores.json"
    req = urllib.request.Request(url, headers={"User-Agent": "skills-intel-bot"})
    with urllib.request.urlopen(req, timeout=30) as response:
        data = _json.loads(response.read())
    if "content" not in data:  # a rate-limit / error payload carries no file content
        raise typer.BadParameter(f"GitHub API returned no content: {data.get('message', data)}")
    # GitHub's contents API returns base64 WITH embedded newlines; strip whitespace so
    # strict decoding accepts it (validate=True rejects the raw newlines).
    content = base64.b64decode("".join(data["content"].split()), validate=True).decode("utf-8")
    scores = _json.loads(content)
    if not isinstance(scores, list) or not all(
        isinstance(row, dict)
        and {"slug", "title", "exposure"} <= row.keys()
        for row in scores
    ):
        raise typer.BadParameter("Downloaded exposure dataset has an invalid schema")
    from .ai_exposure import _FALLBACK
    out = _FALLBACK
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(content, encoding="utf-8")
    console.print(f"[green]Saved {len(scores)} occupation scores to {out}[/]")
    save_db = DEFAULT_DB
    from .ai_exposure import save_to_db
    n = save_to_db(save_db)
    console.print(f"[green]Also saved {n} scores to jobs.db ai_exposure table.[/]")


@app.command("n8n-scrape")
def n8n_scrape(pages: int = typer.Option(5, "--pages", help="Pages per category (25 workflows/page)")) -> None:
    "Scrape n8n workflow templates (AI agents, CRM, support, HR, invoicing, etc.)."
    from .scrape.n8n_templates import scrape_n8n, workflow_stats
    db = DEFAULT_DB
    console.print(f"Scraping n8n templates ({pages} pages × 20 categories)...")
    result = scrape_n8n(db, pages_per_category=pages)
    console.print(f"[green]Done.[/] Total workflows: {result['total']}")
    stats = workflow_stats(db)
    table = Table(title="n8n Workflows by Category")
    table.add_column("Category")
    table.add_column("Total", justify="right")
    table.add_column("Free", justify="right")
    for row in stats:
        table.add_row(row["category"], str(row["total"]), str(row["free"]))
    console.print(table)


@app.command("n8n-search")
def n8n_search(
    keyword: str | None = typer.Option(None, "--keyword", "-k"),
    category: str | None = typer.Option(None, "--category", "-c"),
    top: int = typer.Option(15, "--top"),
) -> None:
    "Search n8n workflow templates by keyword or category."
    from .scrape.n8n_templates import query_workflows, workflow_stats
    db = DEFAULT_DB
    if not keyword and not category:
        stats = workflow_stats(db)
        if not stats:
            console.print("[yellow]No workflows. Run: skills-intel n8n-scrape[/]")
            return
        table = Table(title="n8n Workflow Categories")
        table.add_column("Category")
        table.add_column("Total", justify="right")
        table.add_column("Free", justify="right")
        for row in stats:
            table.add_row(row["category"], str(row["total"]), str(row["free"]))
        console.print(table)
        return
    rows = query_workflows(db, category=category, keyword=keyword, top_n=top)
    if not rows:
        console.print("[yellow]No matching workflows.[/]")
        return
    table = Table(title=f"n8n Workflows: {keyword or category}")
    table.add_column("Name")
    table.add_column("Category")
    table.add_column("Views", justify="right")
    table.add_column("URL")
    for r in rows:
        table.add_row(r["name"][:50], r["category"], str(r["views"]), r["url"])
    console.print(table)


@app.command("hf-scrape")
def hf_scrape() -> None:
    "Discover HuggingFace datasets for occupational intel, agent training, and business comms."
    from .scrape.hf_datasets import scrape_hf_datasets
    db = DEFAULT_DB
    console.print("Discovering HuggingFace datasets...")
    result = scrape_hf_datasets(db)
    console.print(f"[green]Done.[/] Total: {result['total']} ({result['pinned']} pinned + {result['discovered']} discovered)")


@app.command("hf-datasets")
def hf_datasets_cmd(
    category: str | None = typer.Option(None, "--category", "-c",
                                         help="occupational-intel | agent-training | business-comms | job-market | economics"),
    keyword: str | None = typer.Option(None, "--keyword", "-k"),
    top: int = typer.Option(20, "--top"),
) -> None:
    "List HuggingFace datasets indexed by skills-intel."
    from .scrape.hf_datasets import query_datasets
    import sqlite3
    db = DEFAULT_DB
    if not db.exists():
        console.print("[yellow]Run: skills-intel hf-scrape[/]")
        return
    if not category and not keyword:
        # Show category breakdown
        con = sqlite3.connect(str(db))
        rows = con.execute("""
            SELECT category, COUNT(*) n, SUM(downloads) dl FROM hf_datasets
            GROUP BY category ORDER BY n DESC
        """).fetchall()
        table = Table(title="HuggingFace Datasets by Category")
        table.add_column("Category")
        table.add_column("Count", justify="right")
        table.add_column("Total Downloads", justify="right")
        for r in rows:
            table.add_row(r[0], str(r[1]), f"{r[2]:,}")
        console.print(table)
        return
    rows = query_datasets(db, category=category, keyword=keyword, top_n=top)
    table = Table(title=f"HuggingFace Datasets: {category or keyword}")
    table.add_column("Dataset")
    table.add_column("Category")
    table.add_column("Downloads", justify="right")
    table.add_column("URL")
    for r in rows:
        table.add_row(r["dataset_id"], r["category"], f"{r['downloads']:,}", r["url"])
    console.print(table)


@app.command()
def semantic(query: str, top: int = typer.Option(10, "--top")) -> None:
    "Semantic similarity search using sentence embeddings (requires skills-intel[embed])."
    si = _db()
    _ensure_loaded(si)
    try:
        embedder = si.embed()
    except ImportError as e:
        console.print(str(e))
        raise typer.Exit(1)
    results = embedder.semantic_search(query, top_n=top)
    table = Table(title=f"Semantic search: {query}")
    table.add_column("Code")
    table.add_column("Title")
    table.add_column("Top 3 Skills")
    for occ in results:
        skills = ", ".join(f"{s.name} ({s.importance:.1f})" for s in occ.top_skills[:3])
        table.add_row(occ.code, occ.title, skills)
    console.print(table)
