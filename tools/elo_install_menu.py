#!/usr/bin/env python3
"""Simple Textual menu to run the eLO install script and save skill URLs.

Usage:
  python3 tools/elo_install_menu.py
  python3 tools/elo_install_menu.py --run   # run install immediately (non-menu)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Input, Label, RichLog, Static

DEFAULT_INSTALL_CMD = (
    "curl -fsSL https://raw.githubusercontent.com/leonguyen/eLO/refs/heads/main/install.sh | bash"
)
DEFAULT_SKILLS_DIR = Path(
    os.environ.get(
        "ELO_SKILLS_DIR",
        str(Path.home() / ".config" / "opencode" / "skills"),
    )
)
DEFAULT_SKILLS_FILE = Path(
    os.environ.get(
        "ELO_SKILLS_FILE",
        str(DEFAULT_SKILLS_DIR / "skill-urls.json"),
    )
)
LEGACY_SKILLS_FILE = Path.home() / ".config" / "opencode" / "elo-skill-urls.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _normalize_url(url: str) -> str:
    return url.strip()


def _is_valid_url(url: str) -> bool:
    p = urlparse(url)
    return p.scheme in {"http", "https"} and bool(p.netloc)


def _parse_skill_items(data: object) -> list[dict]:
    if not isinstance(data, list):
        return []
    out: list[dict] = []
    for item in data:
        if isinstance(item, str):
            out.append({"url": item, "added_at": None})
        elif isinstance(item, dict) and isinstance(item.get("url"), str):
            out.append({"url": item["url"], "added_at": item.get("added_at")})
    return out


def _load_skill_urls_from_path(path: Path) -> list[dict]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    return _parse_skill_items(data)


def load_skill_urls(path: Path) -> list[dict]:
    items = _load_skill_urls_from_path(path)
    # Backward-compat: migrate legacy root-level file into the skills folder store.
    if not items and path != LEGACY_SKILLS_FILE and LEGACY_SKILLS_FILE.exists():
        legacy = _load_skill_urls_from_path(LEGACY_SKILLS_FILE)
        if legacy:
            try:
                save_skill_urls(path, legacy)
                return legacy
            except Exception:
                return legacy
    return items


def save_skill_urls(path: Path, items: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(items, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


class SkillUrlPage(Screen[None]):
    """Separate page for entering and storing skill markdown URLs."""

    CSS = """
    SkillUrlPage { align: center middle; }
    #url_panel { width: 104; max-width: 124; height: auto; border: round $accent; padding: 1 2; }
    #url_title { text-style: bold; margin-bottom: 1; }
    #url_hint, #url_store { color: $text-muted; }
    #url_hint { margin-bottom: 1; }
    #skill_url_input { margin: 1 0; }
    #url_actions { height: auto; margin: 1 0; }
    #url_actions Button { margin-right: 1; }
    #url_status { margin: 1 0; color: $warning; }
    #url_log { height: 16; border: solid $panel; background: $surface; }
    Button:focus, Input:focus { border: tall $accent; }
    """

    BINDINGS = [
        Binding("escape", "go_back", "Back"),
        Binding("s", "save_url", "Save URL"),
        Binding("l", "refresh_urls", "List URLs"),
        Binding("up", "focus_prev", "Focus prev", show=False),
        Binding("down", "focus_next", "Focus next", show=False),
        Binding("left", "focus_prev", "Focus prev", show=False),
        Binding("right", "focus_next", "Focus next", show=False),
    ]

    def __init__(self, skills_file: Path) -> None:
        super().__init__()
        self.skills_file = skills_file

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Vertical(id="url_panel"):
            yield Label("Skill markdown URL", id="url_title")
            yield Static("Paste a skill markdown URL and save it to the skills folder.", id="url_hint")
            yield Static(f"Store: {self.skills_file}", id="url_store")
            yield Input(
                placeholder="https://raw.githubusercontent.com/.../skill.md",
                id="skill_url_input",
            )
            with Horizontal(id="url_actions"):
                yield Button("Save URL", id="save", variant="primary")
                yield Button("List saved URLs", id="list", variant="default")
                yield Button("Back", id="back", variant="warning")
            yield Static("Status: ready", id="url_status")
            yield RichLog(id="url_log", highlight=True, markup=True, wrap=True)
        yield Footer()

    def on_mount(self) -> None:
        self._refresh_saved_urls()
        self.query_one("#skill_url_input", Input).focus()

    def _set_status(self, text: str) -> None:
        self.query_one("#url_status", Static).update(f"Status: {text}")

    def _log(self, line: str) -> None:
        self.query_one("#url_log", RichLog).write(line)

    def _refresh_saved_urls(self) -> None:
        items = load_skill_urls(self.skills_file)
        log = self.query_one("#url_log", RichLog)
        log.clear()
        log.write(f"[bold]Saved skill URLs ({len(items)}):[/]")
        if not items:
            log.write("  (none yet)")
            return
        for item in items[-20:]:
            url = item.get("url", "")
            added = item.get("added_at") or "unknown time"
            log.write(f"  - {url}  [dim]({added})[/]")

    def action_go_back(self) -> None:
        self.dismiss(None)

    def action_refresh_urls(self) -> None:
        self._refresh_saved_urls()
        self._set_status("listed saved skill URLs")

    def action_save_url(self) -> None:
        self._save_url()

    def action_focus_next(self) -> None:
        self.screen.focus_next()

    def action_focus_prev(self) -> None:
        self.screen.focus_previous()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "skill_url_input":
            self._save_url()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "save":
            self._save_url()
        elif event.button.id == "list":
            self.action_refresh_urls()
        elif event.button.id == "back":
            self.action_go_back()

    def _save_url(self) -> None:
        inp = self.query_one("#skill_url_input", Input)
        url = _normalize_url(inp.value)
        if not url:
            self._set_status("enter a skill markdown URL")
            self._log("[yellow]Please enter a URL.[/]")
            return
        if not _is_valid_url(url):
            self._set_status("invalid URL")
            self._log(f"[red]Invalid URL:[/] {url}")
            return

        items = load_skill_urls(self.skills_file)
        existing = {i.get("url") for i in items}
        if url in existing:
            self._set_status("URL already saved")
            self._log(f"[yellow]Already saved:[/] {url}")
            inp.value = ""
            return

        items.append({"url": url, "added_at": _now_iso()})
        try:
            save_skill_urls(self.skills_file, items)
        except Exception as exc:  # noqa: BLE001
            self._set_status("failed to save URL")
            self._log(f"[red]Failed to save URL:[/] {exc}")
            return

        inp.value = ""
        self._set_status("skill URL saved")
        self._log(f"[green]Saved:[/] {url}")
        self._refresh_saved_urls()


class InstallMenuApp(App):
    CSS = """
    Screen { align: center middle; }
    #panel { width: 104; max-width: 124; height: auto; border: round $accent; padding: 1 2; }
    #title { text-style: bold; margin-bottom: 1; }
    #cmd { color: $text-muted; margin: 1 0; }
    .section { text-style: bold; margin-top: 1; }
    #store_path { color: $text-muted; margin-bottom: 1; }
    #buttons, #skill_buttons, #main_menu { height: auto; margin: 1 0; }
    #main_menu Button { width: 100%; margin-bottom: 1; }
    Button { margin-right: 1; }
    #status { margin: 1 0; color: $warning; }
    RichLog { height: 16; border: solid $panel; background: $surface; }
    Button:focus { text-style: bold reverse; }
    """

    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("1", "run_install", "Install"),
        Binding("2", "add_skill_url", "Skill URL menu"),
        Binding("r", "run_install", "Run install", show=False),
        Binding("a", "add_skill_url", "Add skill URL page", show=False),
        Binding("l", "list_skill_urls", "List URLs"),
        Binding("c", "clear_log", "Clear log"),
        Binding("up", "focus_prev", "Focus prev", show=False),
        Binding("down", "focus_next", "Focus next", show=False),
        Binding("left", "focus_prev", "Focus prev", show=False),
        Binding("right", "focus_next", "Focus next", show=False),
    ]

    def __init__(self, install_cmd: str = DEFAULT_INSTALL_CMD, skills_file: Path = DEFAULT_SKILLS_FILE) -> None:
        super().__init__()
        self.install_cmd = install_cmd
        self.skills_file = skills_file
        self._running = False

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Vertical(id="panel"):
            yield Label("eLO installer menu", id="title")

            yield Label("Main menu", classes="section")
            with Vertical(id="main_menu"):
                yield Button("1. Install (install.sh)", id="run", variant="success")
                yield Button("2. Skill markdown URL menu", id="add_url", variant="primary")

            with Horizontal(id="buttons"):
                yield Button("Clear log", id="clear", variant="warning")
                yield Button("Quit", id="quit", variant="error")

            yield Static(f"Command: {self.install_cmd}", id="cmd")
            yield Static(f"Skill URL store: {self.skills_file}", id="store_path")
            yield Static("Status: idle", id="status")
            yield RichLog(id="log", highlight=True, markup=True, wrap=True)
        yield Footer()

    def on_mount(self) -> None:
        self._refresh_saved_urls()
        self.query_one("#run", Button).focus()

    def action_focus_next(self) -> None:
        self.screen.focus_next()

    def action_focus_prev(self) -> None:
        self.screen.focus_previous()

    def _set_status(self, text: str) -> None:
        self.query_one("#status", Static).update(f"Status: {text}")

    def _log(self, line: str) -> None:
        self.query_one("#log", RichLog).write(line)

    def _refresh_saved_urls(self) -> None:
        items = load_skill_urls(self.skills_file)
        self._log(f"[bold]Saved skill URLs ({len(items)}):[/]")
        if not items:
            self._log("  (none yet)")
            return
        for item in items[-10:]:
            url = item.get("url", "")
            added = item.get("added_at") or "unknown time"
            self._log(f"  - {url}  [dim]({added})[/]")

    def action_clear_log(self) -> None:
        self.query_one("#log", RichLog).clear()
        self._set_status("log cleared")

    def action_list_skill_urls(self) -> None:
        self._refresh_saved_urls()
        self._set_status("listed saved skill URLs")

    def action_add_skill_url(self) -> None:
        self.push_screen(SkillUrlPage(self.skills_file), self._on_skill_page_closed)

    def _on_skill_page_closed(self, _: None) -> None:
        self._refresh_saved_urls()
        self._set_status("returned from skill URL page")

    def action_run_install(self) -> None:
        self._start_install()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "run":
            self._start_install()
        elif event.button.id == "clear":
            self.action_clear_log()
        elif event.button.id == "quit":
            self.exit()
        elif event.button.id == "add_url":
            self.action_add_skill_url()
        elif event.button.id == "list_urls":
            self.action_list_skill_urls()

    def _start_install(self) -> None:
        if self._running:
            self._log("[yellow]Install already running.[/]")
            return
        if not shutil.which("curl") or not shutil.which("bash"):
            self._set_status("missing curl or bash")
            self._log("[red]Error: curl and bash are required.[/]")
            return
        self._running = True
        self._set_status("running install ...")
        self._log(f"[bold cyan]$ {self.install_cmd}[/]")
        self.run_install()

    @work(exclusive=True, thread=False)
    async def run_install(self) -> None:
        log = self.query_one("#log", RichLog)
        try:
            proc = await asyncio.create_subprocess_shell(
                self.install_cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env={**os.environ},
            )
            assert proc.stdout is not None
            while True:
                line = await proc.stdout.readline()
                if not line:
                    break
                log.write(line.decode(errors="replace").rstrip("\n"))
            code = await proc.wait()
            if code == 0:
                self._set_status("completed successfully")
                log.write("[bold green]Install finished (exit 0).[/]")
            else:
                self._set_status(f"failed (exit {code})")
                log.write(f"[bold red]Install failed (exit {code}).[/]")
        except Exception as exc:  # noqa: BLE001
            self._set_status("error")
            log.write(f"[bold red]Error: {exc}[/]")
        finally:
            self._running = False


def _run_direct(cmd: str) -> int:
    proc = os.system(cmd)
    # os.system returns wait status; normalize to exit code
    return proc >> 8 if os.name != "nt" else proc


def main() -> None:
    parser = argparse.ArgumentParser(description="Textual menu for the eLO installer")
    parser.add_argument("--run", action="store_true", help="Run the install command directly (no TUI)")
    parser.add_argument("--cmd", default=DEFAULT_INSTALL_CMD, help="Install command to run")
    parser.add_argument(
        "--skills-file",
        default=str(DEFAULT_SKILLS_FILE),
        help="Path to JSON file where skill markdown URLs are stored (default: ~/.config/opencode/skills/skill-urls.json)",
    )
    parser.add_argument("--add-skill-url", help="Add a skill markdown URL to the store and exit")
    parser.add_argument("--list-skill-urls", action="store_true", help="List saved skill markdown URLs and exit")
    args = parser.parse_args()

    skills_file = Path(args.skills_file)

    if args.add_skill_url:
        url = _normalize_url(args.add_skill_url)
        if not _is_valid_url(url):
            raise SystemExit(f"invalid URL: {url}")
        items = load_skill_urls(skills_file)
        if url not in {i.get("url") for i in items}:
            items.append({"url": url, "added_at": _now_iso()})
            save_skill_urls(skills_file, items)
            print(f"saved: {url}")
        else:
            print(f"already saved: {url}")
        print(f"store: {skills_file}")
        return

    if args.list_skill_urls:
        items = load_skill_urls(skills_file)
        if not items:
            print("(no saved skill URLs)")
        for item in items:
            print(item.get("url", ""))
        return

    if args.run:
        raise SystemExit(_run_direct(args.cmd))

    InstallMenuApp(install_cmd=args.cmd, skills_file=skills_file).run()


if __name__ == "__main__":
    main()
